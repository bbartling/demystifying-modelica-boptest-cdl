within LittleHouse;
model FluxFromVariable "Expose an algebraic Real as a block output (for heat gains)."
  input Real u;
  Modelica.Blocks.Interfaces.RealOutput y;
equation
  y = u;
end FluxFromVariable;