// Offline reference only; no live writes.
function stepBlast(elapsed) {
  if (!Number.isFinite(elapsed) || elapsed < 0) throw Error("Invalid elapsed");
  return {active:elapsed<17999.5, heating:elapsed>3599.5&&elapsed<7199.5,
    cooling:elapsed>10799.5&&elapsed<14399.5};
}
module.exports={stepBlast};
if(require.main===module){
  const assert=require("node:assert/strict");
  for(let k=0;k<144;k++) assert.deepEqual(stepBlast(k*600),
    {active:k<30,heating:k>=6&&k<12,cooling:k>=18&&k<24});
  console.log("PASS: JS schedule");
}
