/** ?boptest= opens the BOPTEST page, ?twin= the EnergyPlus page. Without either the host decides: only the Flask host defaults to BOPTEST. */
export function pageFor(search: string, backend: string): 'twin' | 'boptest' {
  const q = new URLSearchParams(search);
  if (q.has('twin')) return 'twin';
  if (q.has('boptest')) return 'boptest';
  return backend === 'flask' ? 'boptest' : 'twin';
}
