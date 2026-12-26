block BlastTest
  Buildings.Controls.OBC.CDL.Interfaces.RealInput elapsed(unit="s");
  Buildings.Controls.OBC.CDL.Interfaces.BooleanOutput heating;
  Buildings.Controls.OBC.CDL.Interfaces.BooleanOutput cooling;
  Buildings.Controls.OBC.CDL.Interfaces.BooleanOutput active;
  Buildings.Controls.OBC.CDL.Reals.GreaterThreshold a(t=3599.5);
  Buildings.Controls.OBC.CDL.Reals.LessThreshold b(t=7199.5);
  Buildings.Controls.OBC.CDL.Reals.GreaterThreshold c(t=10799.5);
  Buildings.Controls.OBC.CDL.Reals.LessThreshold d(t=14399.5);
  Buildings.Controls.OBC.CDL.Reals.LessThreshold e(t=17999.5);
  Buildings.Controls.OBC.CDL.Logical.And h;
  Buildings.Controls.OBC.CDL.Logical.And q;
equation
  connect(elapsed,a.u);
  connect(elapsed,b.u);
  connect(elapsed,c.u);
  connect(elapsed,d.u);
  connect(elapsed,e.u);
  connect(a.y,h.u1);
  connect(b.y,h.u2);
  connect(c.y,q.u1);
  connect(d.y,q.u2);
  connect(h.y,heating);
  connect(q.y,cooling);
  connect(e.y,active);
end BlastTest;
