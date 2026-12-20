"""Compile the CDL test and drive EnergyPlus at 600-second intervals."""
from pathlib import Path
import sys, subprocess, csv, math
from tempfile import TemporaryDirectory
from contextlib import ExitStack

ROOT = Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parent/"tutorial02"))
from export_fmu import find_omc
sys.path.insert(0,str(ROOT.parent/"tutorial03"))
import run_cosim as base

def main():
    from fmpy import read_model_description, extract
    from fmpy.fmi2 import FMU2Slave
    out=ROOT/"results"
    out.mkdir(exist_ok=True)
    fmu=out/"BlastTest.fmu"
    fmu.unlink(missing_ok=True)
    result=out/"blast.csv"
    result.unlink(missing_ok=True)
    model=(ROOT/"models/BlastTest.mo").as_posix()
    mos=out/"export.mos"
    mos.write_text('loadModel(Buildings, {"13.0.1"});\ngetErrorString();\n'
        f'loadFile("{model}");\ngetErrorString();\n'
        'buildModelFMU(BlastTest, version="2.0", fmuType="cs", fileNamePrefix="BlastTest");\ngetErrorString();\n')
    subprocess.run([find_omc(),mos.name],cwd=out,check=True)
    md=read_model_description(str(fmu))
    refs={v.name:v.valueReference for v in md.modelVariables}
    idf=out/"house.idf"
    info=base.prepare_idf(base.ensure_house_idf(),idf,periods=[(1,1,1,1)],steps_per_hour=6)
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
    for pair in sensors.values(): ex.request_variable(state,*pair)
    rows,errors,handles,acts=[],[],{},[]
    pending={}
    last=None
    k=0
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
                    slave.setReal([refs["elapsed"]],[float(t)])
                    slave.doStep(currentCommunicationPoint=t,communicationStepSize=600)
                    active,heat,cool=slave.getBoolean([refs[n] for n in ("active","heating","cooling")])
                    if tuple(map(bool,(active,heat,cool)))!=(k<30,6<=k<12,18<=k<24):
                        raise RuntimeError(f"FMU schedule mismatch at {t}")
                    heat_sp,cool_sp,avail=base.heat_pump_actuator_targets(heat,cool)
                    pending.update(t_start_s=t,active=int(active),heating=int(heat),cooling=int(cool),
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
        code=api.runtime.run_energyplus(state,["-d",str(out),"-w",str(epw_path()),str(idf)])
        if code or errors: raise RuntimeError(f"EnergyPlus exit {code}: {errors}")
    if len(rows)!=144 or sum(r["heating"] for r in rows)!=6 or sum(r["cooling"] for r in rows)!=6:
        raise RuntimeError("Unexpected timestep counts")
    with result.open("w",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    import matplotlib.pyplot as plt
    fig,axes=plt.subplots(3,1,sharex=True)
    t=[r["t_start_s"]/3600 for r in rows]
    for key in ("zone_C","outdoor_C","supply_C"): axes[0].plot(t,[r[key] for r in rows],label=key)
    for key in ("heating","cooling","active"): axes[1].step(t,[r[key] for r in rows],where="post",label=key)
    for key in ("heat_W","cool_W"): axes[2].plot(t,[r[key] for r in rows],label=key)
    for ax in axes: ax.legend()
    axes[2].set_xlabel("Simulated hours")
    fig.tight_layout()
    fig.savefig(out/"blast.png")
    print("PASS: FMU schedule and 144 samples", result)
    # Zone sensible output is independent of command readback. It cannot identify compressor stages.
    for call, sensor in (("heating", "heat_W"), ("cooling", "cool_W")):
        peak = max(r[sensor] for r in rows if r[call])
        print(f"{call} request: peak zone sensible rate {peak:.1f} W")
        if peak <= 0:
            print(f"INCONCLUSIVE: no positive {call} delivery during the request")
    print("Compare against a loaded baseline before attributing delivery to the command.")

if __name__=="__main__": main()
