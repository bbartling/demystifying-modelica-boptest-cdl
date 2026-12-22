"""Compile the CDL test and drive EnergyPlus at 600-second intervals.

Three runs use the same FMU schedule:
  january        from midnight on Jan 1. The cooling request has no load, on purpose.
  july           from noon on Jul 18, a hot day. The cooling request has a load.
  july_withheld  the same July run, but the cooling call is not passed on: the matched baseline.
"""
from pathlib import Path
import sys, subprocess, csv, math
from tempfile import TemporaryDirectory
from contextlib import ExitStack

ROOT = Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parent/"tutorial02"))
from export_fmu import find_omc
sys.path.insert(0,str(ROOT.parent/"tutorial03"))
import run_cosim as base

# name: (month, day), hour the schedule starts, pass the cooling call on?, result file
CASES = {"january": ((1, 1), 0, True, "blast.csv"),
         "july": ((7, 18), 12, True, "blast_july.csv"),
         "july_withheld": ((7, 18), 12, False, "blast_july_withheld.csv")}
MIN_COMPRESSOR_W = 200.0      # well above crankcase or standby power
MIN_COOLING_W = 500.0
MAX_START_DIFFERENCE_K = 0.01


def cooling_verdict(rows, baseline=None):
    """What one cooling request proves. Returns (verdict, reason); the verdict is proven, inconclusive or failed.

    A command readback, a running fan or a cold room is not proof. Proof needs the compressor to use power and run,
    heat to leave the room, and a matched run without the call in which neither happens.
    """
    on = [r for r in rows if r["requested_cooling"]]
    if not on:
        return "inconclusive", "no cooling request in this run"
    loaded = [r for r in on if r["zone_start_C"] > r["command_cool_sp"]]
    if not loaded:
        warmest = max(r["zone_start_C"] for r in on)
        return "inconclusive", (f"no load: the room was at most {warmest:.1f} C, below the {on[0]['command_cool_sp']:g} C "
                                "cooling setpoint, so the compressor had no reason to start")
    if len(loaded) != len(on):
        return "inconclusive", f"the room called for cooling on only {len(loaded)} of {len(on)} intervals"
    if baseline is None:
        return "inconclusive", "no matched run without the cooling call"
    by_time = {r["t_start_s"]: r for r in baseline}
    if set(by_time) != {r["t_start_s"] for r in rows}:
        return "inconclusive", "the matched run covers other intervals"
    first = on[0]["t_start_s"]
    drift = max((abs(r["zone_C"] - by_time[r["t_start_s"]]["zone_C"]) for r in rows if r["t_start_s"] < first), default=0)
    if drift > MAX_START_DIFFERENCE_K:
        return "inconclusive", f"the runs already differ by {drift:.2f} K before the request"
    off = [by_time[r["t_start_s"]] for r in on]
    if any(r["cool_compressor_W"] >= MIN_COMPRESSOR_W for r in off):
        return "inconclusive", "the compressor also ran in the matched run"
    mean = lambda xs, key: sum(r[key] for r in xs) / len(xs)
    if min(r["cool_compressor_W"] for r in on) < MIN_COMPRESSOR_W or min(r["cool_runtime"] for r in on) <= 0:
        return "failed", "the room was above setpoint but the compressor did not run in every interval"
    if mean(on, "cool_W") - mean(off, "cool_W") < MIN_COOLING_W:
        return "failed", "the compressor ran but the room got no more cooling than in the matched run"
    return "proven", (f"compressor {mean(on, 'cool_compressor_W'):.0f} W against {mean(off, 'cool_compressor_W'):.0f} W, "
                      f"room cooling {mean(on, 'cool_W'):.0f} W against {mean(off, 'cool_W'):.0f} W, room at the end "
                      f"{on[-1]['zone_C']:.1f} C against {off[-1]['zone_C']:.1f} C")


def heating_verdict(rows):
    """Name the source of the heat. Below its outdoor limit the compressor is locked out and backup heat runs."""
    on = [r for r in rows if r["requested_heating"]]
    if not on or max(r["heat_W"] for r in on) <= 0:
        return "inconclusive", "no heat reached the room during the request"
    mean = lambda key: sum(r[key] for r in on) / len(on)
    return "proven", (f"{mean('heat_W'):.0f} W of heat to the room from {mean('heat_compressor_W'):.0f} W compressor "
                      f"and {mean('backup_heat_W'):.0f} W backup electric heat at {mean('outdoor_C'):.1f} C outdoors")


def main():
    out=ROOT/"results"
    out.mkdir(exist_ok=True)
    fmu=out/"BlastTest.fmu"
    fmu.unlink(missing_ok=True)
    for *_, name in CASES.values(): (out/name).unlink(missing_ok=True)
    model=(ROOT/"models/BlastTest.mo").as_posix()
    mos=out/"export.mos"
    mos.write_text('loadModel(Buildings, {"13.0.1"});\ngetErrorString();\n'
        f'loadFile("{model}");\ngetErrorString();\n'
        'buildModelFMU(BlastTest, version="2.0", fmuType="cs", fileNamePrefix="BlastTest");\ngetErrorString();\n')
    subprocess.run([find_omc(),mos.name],cwd=out,check=True)
    results={name: run_case(out,fmu,name) for name in CASES}
    print("PASS: FMU schedule and 144 samples in each of", ", ".join(CASES))
    plot(out/"blast.png",results["january"])
    plot(out/"blast_july.png",results["july"],results["july_withheld"])
    verdicts={
        "January heating": heating_verdict(results["january"]),
        "January cooling": cooling_verdict(results["january"]),
        "July cooling": cooling_verdict(results["july"],results["july_withheld"]),
    }
    for name,(verdict,reason) in verdicts.items(): print(f"{name} request: {verdict.upper()} - {reason}")
    if verdicts["July cooling"][0]!="proven" or verdicts["January cooling"][0]!="inconclusive":
        raise RuntimeError("Unexpected cooling verdict; read the reasons above")

def run_case(out,fmu,name):
    from fmpy import read_model_description, extract
    from fmpy.fmi2 import FMU2Slave
    (month,day),start_hour,pass_cooling,file_name=CASES[name]
    result=out/file_name
    md=read_model_description(str(fmu))
    refs={v.name:v.valueReference for v in md.modelVariables}
    idf=out/f"house_{name}.idf"
    info=base.prepare_idf(base.ensure_house_idf(),idf,periods=[(month,day,month,day)],steps_per_hour=6)
    sys.path.insert(0,str(base.LESSON05))
    from viewer_paths import epw_path
    sys.path.insert(0,str(base.energyplus_dir()))
    from pyenergyplus.api import EnergyPlusAPI
    api=EnergyPlusAPI()
    ex=api.exchange
    state=api.state_manager.new_state()
    sensors={"zone_C":("Zone Mean Air Temperature",base.ZONE_NAME),
        "outdoor_C":("Site Outdoor Air Drybulb Temperature","Environment"),
        "supply_C":("System Node Temperature",info["supply_node"]),
        "flow_kg_s":("System Node Mass Flow Rate",info["supply_node"]),
        "heat_W":(base.HEAT_RATE,base.ZONE_NAME),
        "cool_W":(base.COOL_RATE,base.ZONE_NAME)}
    equipment={"unit_electric_W":"unit_electric_W","heat_compressor_W":"heat_compressor_W","backup_heat_W":"backup_heat_W",
        "cool_compressor_W":"cool_compressor_W","cool_runtime":"cool_compressor_runtime"}
    sensors.update({n:base.EQUIPMENT_REPORTS[key][:2] for n,key in equipment.items()})
    for pair in sensors.values(): ex.request_variable(state,*pair)
    rows,errors,handles,acts=[],[],{},[]
    pending={}
    last=None
    k=-start_hour*6  # schedule intervals; negative before the schedule starts
    with ExitStack() as stack:
        stack.callback(api.state_manager.delete_state,state)
        tmp=stack.enter_context(TemporaryDirectory())
        extract(str(fmu),unzipdir=tmp)
        slave=FMU2Slave(guid=md.guid,unzipDirectory=tmp,
            modelIdentifier=md.coSimulation.modelIdentifier,instanceName="blast")
        slave.instantiate()
        stack.callback(slave.freeInstance)
        slave.setupExperiment(startTime=0)
        slave.enterInitializationMode()
        slave.setReal([refs["elapsed"]],[0.0])
        slave.exitInitializationMode()
        stack.callback(slave.terminate)
        def ready(st):
            return ex.api_data_fully_ready(st) and ex.kind_of_sim(st)==3 and not ex.warmup_flag(st)
        def fail(st,exc):
            errors.append(str(exc))
            api.runtime.stop_simulation(st)
        def begin(st):
            nonlocal k,last
            if not ready(st) or errors: return
            try:
                if not handles:
                    handles.update({n:ex.get_variable_handle(st,*p) for n,p in sensors.items()})
                    acts.extend(ex.get_actuator_handle(st,base.THERMOSTAT_COMPONENT,n,base.ZONE_NAME)
                        for n in (base.ACTUATOR_HEAT_SP,base.ACTUATOR_COOL_SP))
                    acts.append(ex.get_actuator_handle(
                        st,base.SCHEDULE_COMPONENT,base.ACTUATOR_SCHEDULE_VALUE,base.AVAILABILITY_SCHEDULE))
                    if min([*handles.values(),*acts])<0: raise RuntimeError("Missing API handle")
                stamp=(ex.day_of_month(st),ex.hour(st),ex.zone_time_step_number(st))
                if stamp!=last:
                    t=k*600
                    active=heat=cool=False
                    if k>=0:
                        slave.setReal([refs["elapsed"]],[float(t)])
                        slave.doStep(currentCommunicationPoint=t,communicationStepSize=600)
                        active,heat,cool=map(bool,slave.getBoolean([refs[n] for n in ("active","heating","cooling")]))
                        if (active,heat,cool)!=(k<30,6<=k<12,18<=k<24):
                            raise RuntimeError(f"FMU schedule mismatch at {t}")
                    applied=cool and pass_cooling
                    heat_sp,cool_sp,avail=base.heat_pump_actuator_targets(heat,applied)
                    pending.update(t_start_s=t+start_hour*3600,active=int(active),requested_heating=int(heat),
                        requested_cooling=int(cool),heating=int(heat),cooling=int(applied),
                        command_heat_sp=heat_sp if active else "",command_cool_sp=cool_sp if active else "",
                        command_avail=avail if active else "",
                        zone_start_C=ex.get_variable_value(st,handles["zone_C"]))
                    k+=1
                    last=stamp
                if pending.get("active"):
                    ex.set_actuator_value(st, acts[0], float(pending["command_heat_sp"]))
                    ex.set_actuator_value(st, acts[1], float(pending["command_cool_sp"]))
                    ex.set_actuator_value(st, acts[2], float(pending["command_avail"]))
                else:
                    for a in acts: ex.reset_actuator(st,a)
            except Exception as exc: fail(st,exc)
        def end(st):
            if not ready(st) or errors or not pending: return
            try:
                values={n:ex.get_variable_value(st,h) for n,h in handles.items()}
                if not all(map(math.isfinite,values.values())): raise RuntimeError("Nonfinite sensor")
                rows.append(dict(pending,**values))
                pending.clear()
            except Exception as exc: fail(st,exc)
        api.runtime.callback_begin_zone_timestep_after_init_heat_balance(state,begin)
        api.runtime.callback_end_zone_timestep_after_zone_reporting(state,end)
        code=api.runtime.run_energyplus(state,["-d",str(out/name),"-w",str(epw_path()),str(idf)])
        if code or errors: raise RuntimeError(f"EnergyPlus exit {code}: {errors}")
    if len(rows)!=144 or sum(r["heating"] for r in rows)!=6 or sum(r["requested_cooling"] for r in rows)!=6:
        raise RuntimeError("Unexpected timestep counts")
    with result.open("w",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return rows

def plot(path,rows,baseline=None):
    import matplotlib.pyplot as plt
    fig,axes=plt.subplots(3,1,sharex=True,figsize=(8,7))
    t=[r["t_start_s"]/3600 for r in rows]
    for key,label in (("zone_C","room"),("outdoor_C","outdoor"),("supply_C","supply air")):
        axes[0].plot(t,[r[key] for r in rows],label=label)
    if baseline: axes[0].plot(t,[r["zone_C"] for r in baseline],"k--",label="room, cooling call withheld")
    for key in ("heating","cooling","active"): axes[1].step(t,[r[key] for r in rows],where="post",label=key)
    for key,label in (("heat_W","heat to room"),("cool_W","cooling to room"),("heat_compressor_W","heating compressor"),
                      ("cool_compressor_W","cooling compressor"),("backup_heat_W","backup electric heat")):
        axes[2].plot(t,[r[key] for r in rows],label=label)
    for ax,label in zip(axes,("degC","call","W")):
        ax.set_ylabel(label)
        ax.legend(fontsize=7,loc="center left",bbox_to_anchor=(1.0,0.5))
    axes[2].set_xlabel("Hour of the simulated day")
    fig.tight_layout()
    fig.savefig(path,dpi=120)
    plt.close(fig)

if __name__=="__main__": main()
