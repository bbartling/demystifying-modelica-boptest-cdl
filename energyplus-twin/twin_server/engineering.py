"""One report for an engineer or an AI: every step in the same form, with what proves it, how sure it is, and how to go back.

It collects what other modules found (advice.py for physics, plausibility.py for HVAC, timesteps.py for the time step) and adds nothing
to a model. `kind` keeps two things apart that are often mixed: a `method` is how EnergyPlus computes, and is chosen by what the
building needs. A `calibration` input is a property of the building, and is fitted to measurements at fixed methods. A method is never
chosen because a bill then fits better.
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping

from . import advice, graph, idf, physics, plausibility, timesteps
from .physics import CHANGING, CONDFD, CTF, EMPD, FINE, HAMT

FORMAT = "twin-engineering-report/v1"
KINDS = {"method": "how EnergyPlus computes. Chosen by what the building needs, never by the fit to a bill", "numerics": "the length of steps. A finer one costs time; it is not more measured", "hvac": "a question about equipment or its operation, for a person",
         "calibration": "a property of the building that measurements can determine, at fixed methods"}
DECISIONS = {"leave": "nothing speaks for a change", "try_in_a_copy": "compare in an experiment or a candidate; the active model stays", "ask": "somebody has to look or measure first"}
ROLLBACK = "Nothing is active before a candidate is published. After that: POST /api/model/revert with the earlier version id. The calibration score belongs to the earlier text and comes back with it."
IOR = "Input Output Reference 26.1"
CALIBRATION = ("ZoneInfiltration:DesignFlowRate", "ZoneInfiltration:EffectiveLeakageArea", "ElectricEquipment", "Lights", "People", "InternalMass", "ZoneCapacitanceMultiplier:ResearchSpecial")


class Report:
    def __init__(self, text: str, sch: idf.Schema, engine: Mapping[str, Any] | None):
        self.b = advice.Building(text, sch, engine)
        self.r, self.m, self.text = self.b.r, self.b.m, text
        self.asked = {q["id"]: q for q in advice.questions(self.b)}
        self.tests = {e["id"]: e for e in advice.experiments(self.b, text)}
        self.catalog = {s["id"]: s for s in physics.catalog()["settings"]}
        doc = graph.build(self.m, [])
        self.ids = {(e["type"].casefold(), e["name"].casefold()): e["id"] for e in doc["equipment"]} | {("zone", z["name"].casefold()): z["id"] for z in doc["zones"]}
        self.engine = {"version": "26.1", "basis": "engine: EnergyPlus reported it for exactly this model" if engine else "rule: predicted from the text; check the model to have EnergyPlus confirm it"}
        self.steps: list[dict[str, Any]] = []

    def objects(self, rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
        seen, out = set(), []
        for p in rows:
            key = (p["object"], p.get("name"))
            if p["object"] and key not in seen:
                seen.add(key)
                out.append({"id": self.ids.get((p["object"].casefold(), str(p.get("name") or "").casefold())), "object": p["object"], "name": p.get("name"), "line": p.get("line")})
        return out

    def add(self, ident: str, kind: str, decision: str, reason: str, objects: list[dict[str, Any]], evidence: list[dict[str, Any]], confidence: tuple[str, str], *, setting: str | None = None, assumptions: Iterable[str] = (), references: Iterable[str] = (),
            change: list[dict[str, Any]] | None = None, needs: Iterable[str] = (), proof: Mapping[str, Any] | None = None, look_at: str = "", leave_when: str = "", units: str | None = None) -> None:
        s = self.catalog.get(setting or "", {})
        self.steps.append({"id": ident, "kind": kind, "decision": decision, "reason": reason, "objects": objects[:50], "more_objects": max(0, len(objects) - 50), "evidence": evidence[:50], "confidence": {"level": confidence[0], "why": confidence[1]}, "engine": self.engine if kind in ("method", "numerics") else {"version": "26.1", "basis": "rule: read from the text of the model. A run or a measurement can show more"},
                           "assumptions": [a for a in assumptions if a], "units": units or s.get("units"), "references": [r for r in (*references, s.get("source")) if r], "proposed_change": {"changes": change, "preview": "POST /api/model/physics/preview", "stage": "POST /api/model/physics/stage"} if change else None,
                           "prerequisites": list(needs), "rollback": ROLLBACK if change else "Nothing to go back from: no change is proposed.", "proof_of_effect": {"experiment": proof, "look_at": look_at} if proof or look_at else None, "leave_alone_when": leave_when})

    def setting(self, key: str) -> tuple[Any, list[dict[str, Any]], list[dict[str, Any]]]:
        """Value, object and evidence of a building-wide setting."""
        s, value = self.catalog[key], self.r.value(key)
        item = self.m.one(s["object"]) if s["object"] else None
        row = {"object": s["object"], "name": item.get(0) or None if item else None, "line": item.line if item else None}
        return value, self.objects([row]), [{**row, "field": s["idf_field"], "value": value, "note": "" if item else "not in the model: the default of EnergyPlus counts"}]

    def test(self, key: str) -> dict[str, Any] | None:
        e = self.tests.get(key)
        return {"route": "POST /api/experiments", "body": e["body"], "note": e["note"]} if e and e["runnable"] else None

    def answer(self, key: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        rows = list({(p["object"], p["name"]): p for a in self.asked[key]["affected"] for p in a.get("proof", ())}.values())
        return self.objects(rows), [{**p, "field": None, "value": None} for p in rows]

    # --- methods ---
    def conduction(self) -> None:
        used = self.r.methods()
        value, own, seen = self.setting("conduction")
        melts, heavy, wet = self.asked["phase_change"], self.asked["high_mass"], self.asked["moisture"]
        changing = melts["applies"]
        sure = ("high", "the method follows from the material data in the text")
        if changing and CONDFD not in used:
            o, e = self.answer("phase_change")
            data = [x for x in melts["missing"] if not x.startswith(CONDFD)]  # the method itself is what is proposed
            names = sorted({p["name"] for p in o if p["object"] in CHANGING})
            self.add("conduction_ctf", "method", "ask" if data else "try_in_a_copy", f"{', '.join(names)}: the properties change with temperature, but conduction transfer functions take them as constant. In {len(melts['affected'])} surfaces the layer is a normal material.", o, e + seen, sure, setting="conduction",
                     change=[{"id": "conduction", "value": CONDFD}, {"id": "timestep", "value": max(FINE, self.r.steps())}] if not data else None, needs=[*data, *([melts["refusal"]] if data and melts["refusal"] else [])],
                     proof=self.test("conduction"), look_at="inside surface temperature of the layer, and the peak load", leave_when="no material has properties that change with temperature")
        else:
            o, e = self.answer("high_mass")
            self.add("conduction_ctf", "method", "leave", (heavy["answer"] if heavy["applies"] else "No surface is heavy.") + (" Conduction transfer functions are exact for constant properties, also for heavy walls." if CTF in used or EMPD in used else " No surface uses conduction transfer functions."),
                     o or own, e + seen, sure, setting="conduction", assumptions=["thickness, conductivity, density and specific heat in the text are those of the building", heavy["uncertainty"]], proof=self.test("conduction"), look_at="both methods should agree; a large difference is a numerical problem", leave_when="always, while the properties are constant and moisture does not matter")
        if CONDFD in used and not changing:
            self.add("conduction_condfd", "method", "try_in_a_copy", "Finite differences are used although no material changes with temperature. They are several times slower and bring nothing here if both methods agree.", own, seen, sure, setting="condfd_scheme",
                     change=[{"id": "conduction", "value": CTF}] if value == CONDFD else None, needs=[] if value == CONDFD else ["the method is set for single surfaces; change it there"], proof=self.test("conduction"), look_at="inside surface temperature and peak load", leave_when="a material changes with temperature")
        else:
            self.add("conduction_condfd", "method", "leave", f"In use, with {self.r.steps()} steps per hour in the text; EnergyPlus needs {FINE} or more." if CONDFD in used else "Not in use, and no material needs it.", own, seen, sure, setting="condfd_scheme",
                     needs=[] if CONDFD in used else [melts["refusal"] or ""], look_at="the node distance: repeat with a smaller space discretization", leave_when="no material changes with temperature")
        for name, method in (("empd", EMPD), ("hamt", HAMT)):
            inside, bad = method in used, wet["missing"]
            o, e = self.answer("moisture") if inside else (own, seen)
            self.add(f"moisture_{name}", "method", "ask" if inside and bad else "leave", wet["answer"] if inside else "Not in use. " + ("Without data of the inner layers it can not be added, and a guess is worse than the simple method." if name == "empd" else "It needs measured moisture data of every layer."), o, e, sure if not bad else ("medium", "data is missing"), setting="conduction",
                     assumptions=[advice.LIMITS[name]], needs=bad if inside else [wet["refusal"] or ""], proof=self.test("moisture") if inside else None, look_at="room humidity over some days, against a sensor", leave_when="nobody asks about humidity, or the sorption data is not measured")

    def convection(self) -> None:
        for side in ("inside", "outside"):
            value, own, seen = self.setting(f"{side}_convection")
            vav = self.asked["overhead_vav"]
            ask = side == "inside" and vav["applies"] and vav["valid"] is False
            o, e = self.answer("overhead_vav") if ask else (own, seen)
            self.add(f"convection_{side}", "method", "try_in_a_copy" if ask and self.test("inside_convection") else "ask" if ask else "leave", vav["answer"] if ask else f"{value}. " + ("It fits rooms with little forced air." if side == "inside" else "It follows wind and surface temperature."), o or own, e,
                     ("medium", "coefficients in real rooms differ by a factor of two and more, and the text does not say how air moves"), setting=f"{side}_convection", needs=vav["missing"] if ask else [], assumptions=["no measured coefficient is in the text"], proof=self.test(f"{side}_convection") or self.test("inside_convection"),
                     look_at="surface temperatures and the peak load", leave_when="the experiment changes less than the limits of your question", units="W/(m² K)")

    def solar(self) -> None:
        value, own, seen = self.setting("solar")
        shades = [i for i in self.m.items if i.kind.casefold().startswith("shading:")]
        inner = "interiorandexterior" in str(value).casefold()
        no_shadow = str(value).casefold() == "minimalshadowing"
        self.add("solar_distribution", "method", "try_in_a_copy" if no_shadow and shades else "ask" if inner else "leave", f"{value}. " + (f"The model has {len(shades)} shading objects, and this choice does not let them shade." if no_shadow and shades else "It sends the beam to the surface that it hits, which is right only in a convex zone." if inner else "All beam sunlight falls on the floor of the zone. That is right for most energy questions."),
                 own + self.objects({"object": i.kind, "name": i.get(0), "line": i.line} for i in shades[:20]), seen, ("medium" if inner else "high", "whether a zone is convex is not checked here" if inner else "the choice and the shading objects are in the text"), setting="solar",
                 change=[{"id": "solar", "value": "FullExterior"}] if no_shadow and shades else None, needs=["every zone is convex and closed; see GET /api/model/geometry"] if inner else [], proof=self.test("solar"), look_at="solar gain and cooling peak on a clear day", leave_when="nobody asks where in the room the sun falls")

    def zone_air(self) -> None:
        value, own, seen = self.setting("zone_air")
        third = str(value).casefold() == "thirdorderbackwarddifference"
        self.add("zone_air_integration", "method", "leave", f"{value}. " + ("The usual choice, stable for steps of 15 minutes and less." if third else "A deliberate choice. It allows longer steps and is not more accurate for that reason."), own, seen, ("high", "it is in the text or the default"), setting="zone_air",
                 proof=self.test("zone_air"), look_at="room temperature after a jump of the load", leave_when="the time step experiment shows no jumps from step to step")

    # --- numerics ---
    def step(self, study: Mapping[str, Any] | None) -> None:
        value, own, seen = self.setting("timestep")
        n = self.r.steps()
        body = {"route": "POST /api/experiments/timesteps", "body": {"steps": sorted({6, 60} - {n})}, "note": "Same equipment and sized again, in two groups."}
        found = [{"object": "experiment", "name": study["id"], "line": None, "field": "says", "value": w, "note": "simulated"} for w in study["result"]["says"]] if study else []
        same = [g for g in study["result"]["groups"] if g["group"] == "fixed"] if study else []
        others = [c for g in same if g.get("usable", True) for c in g["cases"] if c["steps_per_hour"] != study["result"]["source_steps"]]
        large = any(c.get("large") for c in others)
        whole = bool(others) and all(g["state"] == "done" and g.get("usable", True) for g in same) and all(c.get("verdict") == "alike" for c in others)  # an older result has no verdict and proves nothing here
        self.add("zone_timestep", "numerics", "try_in_a_copy" if n < 4 or large else "leave", f"{n} steps per hour. " + ("EnergyPlus recommends six, and four at the least with HVAC." if n < 4 else "With the same equipment, other steps change more than the limits of the experiment." if large else "Compared: with the same equipment other steps change less than the screening limits of this service." if whole else "Compared, and not everything could be: whether the step matters stays open." if study else "Not compared yet for this model."),
                 own, seen + found, ("high", "simulated for this model") if whole or large else ("medium", "the comparison has gaps, see its text") if study else ("medium", "the size of the effect is not known before the experiment"), setting="timestep", references=[f"{IOR}, Timestep"], change=[{"id": "timestep", "value": 6}] if n < 4 else None,
                 needs=["compare with fixed sizes first, so that other equipment is not taken for an effect of the step"], proof=body, look_at="energy, peaks over one common window, unmet hours and room temperatures", leave_when="the accepted calibration was made with this step and the experiment shows small differences")
        open_, average = timesteps.open_sizes(self.m), next((i for i in self.m.all("Sizing:Parameters")), None)
        minutes = 60 if average is None or not average.get(2) else (idf.number(average.get(2)) or 0) * 60 / n
        self.add("sizing_timestep", "numerics", "leave", f"EnergyPlus sizes {len(open_)} fields. It takes the highest mean over {minutes:g} minutes, so another time step gives other equipment." if open_ else "No equipment field is autosized, so the time step changes no size.",
                 self.objects({"object": i.kind, "name": i.get(0), "line": i.line} for i, _, _ in open_), [{"object": "Sizing:Parameters", "name": None, "line": average.line if average else None, "field": "Timesteps in Averaging Window", "value": average.get(2) if average else "", "note": "blank: one hour"}],
                 ("high", "the open fields are in the text"), references=[f"{IOR}, Sizing:Parameters"], proof=body if open_ else None, look_at="copied_sizes_proof and sizes in the result", leave_when="always. When the step has to change, write the sizes into the model first", units="minutes")

    # --- questions for people, and what can be fitted ---
    def hvac(self) -> None:
        for f in plausibility.design(self.m)["findings"]:
            if f["state"] == "fine":
                continue
            rows = [{"object": e["object"], "name": e["name"], "line": e["line"]} for e in f["evidence"]]
            self.add(f["id"], "hvac", "ask", f["claim"], self.objects(rows), f["evidence"], ("medium", f["uncertainty"] or "it is read from the text; the real system can differ") if f["state"] == "attention" else ("low", f["uncertainty"] or "the text does not say"), assumptions=[f"It can be right: {x}" for x in f["exceptions"]],
                     needs=[f["next_measurement"]] if f["next_measurement"] else [], look_at="GET /api/model/plausibility?run_id= of a run, and the same point in the building", leave_when="one of the exceptions holds")

    def fitted(self) -> None:
        rows = [{"object": i.kind, "name": i.get(0), "line": i.line} for i in self.m.all(*CALIBRATION)]
        self.add("calibration_inputs", "calibration", "ask" if rows else "leave", f"{len(rows)} objects hold properties that measurements can determine: air leakage, gains and mass." if rows else "The model has no usual calibration input.", self.objects(rows), [], ("low", "which of them the measurements can determine is not known before the calculation"),
                 references=["ASHRAE Guideline 14"], needs=["measured data of the building", "POST /api/calibration/identifiability says what this data can determine", "a period that is kept away from the fit"], look_at="score on the period that was kept away", leave_when="an accepted calibration exists and the building did not change")


def report(text: str, sch: idf.Schema | None, engine: Mapping[str, Any] | None = None, study: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """study: a finished time step experiment of exactly this text."""
    if sch is None:
        raise ValueError("this EnergyPlus has no Energy+.schema.epJSON, which names the fields")
    r = Report(text, sch, engine)
    for part in (r.conduction, r.convection, r.solar, r.zone_air):
        part()
    r.step(study)
    r.hvac()
    r.fitted()
    for s in r.steps:
        s["prerequisites"] = [n for n in s["prerequisites"] if n]
    return {"format": FORMAT, "kinds": KINDS, "decisions": DECISIONS, "counts": {d: sum(s["decision"] == d for s in r.steps) for d in DECISIONS}, "steps": r.steps, "findings": r.b.findings,
            "never": ["choose a method or a step because a bill then fits better", "change a method and a calibration input in one step", "write to equipment because of this report"]}
