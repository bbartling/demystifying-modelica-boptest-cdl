import data from './house.json';

export const sum = (xs: number[]) => xs.reduce((a,b) => a+b, 0);
export function score(months: number[], bills = data.bills) {
  if (months.length !== bills.length || bills.length < 2 || sum(bills) <= 0) throw Error('Invalid monthly series');
  const errors = months.map((v,i) => bills[i] - v);
  const mean = sum(bills) / bills.length, df = bills.length - 1;
  return { bias: 100 * sum(errors) / df / mean, cv: 100 * Math.sqrt(sum(errors.map(x => x*x)) / df) / mean };
}
export function bestCase(inputs: number[], locked: boolean[]) {
  return data.grid.filter(row => row.inputs.every((x,i) => !locked[i] || inputs[i] === x))
    .sort((a,b) => score(a.months).cv - score(b.months).cv)[0];
}
