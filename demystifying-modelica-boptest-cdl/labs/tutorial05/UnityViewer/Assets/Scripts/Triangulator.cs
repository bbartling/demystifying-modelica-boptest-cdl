using System.Collections.Generic;
using UnityEngine;

namespace EPViewer
{
    /// <summary>Planar polygon triangulation (ear clipping) with optional holes (windows cut from walls).</summary>
    public static class Triangulator
    {
        public static Vector3 Normal(IList<Vector3> p)
        {
            Vector3 n = Vector3.zero;
            for (int i = 0; i < p.Count; i++)
            {
                var a = p[i]; var b = p[(i + 1) % p.Count];
                n.x += (a.y - b.y) * (a.z + b.z);
                n.y += (a.z - b.z) * (a.x + b.x);
                n.z += (a.x - b.x) * (a.y + b.y);
            }
            return n.sqrMagnitude > 1e-12f ? n.normalized : Vector3.up;
        }

        static float Area(List<Vector2> p)
        {
            float a = 0; for (int i = 0; i < p.Count; i++) { var u = p[i]; var v = p[(i + 1) % p.Count]; a += u.x * v.y - v.x * u.y; }
            return a * 0.5f;
        }

        /// <summary>Returns triangles (indices into the combined vertex list outer+holes) wound counter-clockwise around normal n.</summary>
        public static List<Vector3> Triangulate(List<Vector3> outer, List<List<Vector3>> holes, out Vector3 n)
        {
            n = Normal(outer);
            var ax = Mathf.Abs(n.x) > 0.9f ? Vector3.up : Vector3.right;
            var u = Vector3.Cross(n, ax).normalized; var w = Vector3.Cross(n, u);
            System.Func<Vector3, Vector2> P = q => new Vector2(Vector3.Dot(q, u), Vector3.Dot(q, w));
            var pts3 = new List<Vector3>(outer);
            var poly = new List<int>();
            var pts = new List<Vector2>();
            foreach (var q in outer) pts.Add(P(q));
            for (int i = 0; i < outer.Count; i++) poly.Add(i);
            if (Area(pts) < 0) poly.Reverse();

            if (holes != null)
            {
                // sort holes by max x (rightmost first), bridge each into the outer ring
                var hs = new List<List<Vector3>>(holes);
                hs.Sort((a, b) => MaxX(b, P).CompareTo(MaxX(a, P)));
                foreach (var h in hs)
                {
                    int start = pts3.Count;
                    var hp = new List<Vector2>();
                    foreach (var q in h) { pts3.Add(q); pts.Add(P(q)); hp.Add(P(q)); }
                    var hidx = new List<int>(); for (int i = 0; i < h.Count; i++) hidx.Add(start + i);
                    if (Area(hp) > 0) hidx.Reverse(); // holes clockwise
                    // rightmost hole vertex
                    int hm = 0; for (int i = 1; i < hidx.Count; i++) if (pts[hidx[i]].x > pts[hidx[hm]].x) hm = i;
                    var M = pts[hidx[hm]];
                    // nearest visible outer vertex: closest vertex with x >= M.x whose segment does not cross ring edges
                    int best = -1; float bd = float.MaxValue;
                    for (int i = 0; i < poly.Count; i++)
                    {
                        var c = pts[poly[i]];
                        if (c.x < M.x - 1e-5f) continue;
                        float d = (c - M).sqrMagnitude;
                        if (d >= bd) continue;
                        if (CrossesRing(M, c, poly, pts) || CrossesRing(M, c, hidx, pts)) continue;
                        bd = d; best = i;
                    }
                    if (best < 0) { pts3.RemoveRange(start, h.Count); pts.RemoveRange(start, h.Count); continue; }
                    var merged = new List<int>();
                    for (int i = 0; i <= best; i++) merged.Add(poly[i]);
                    for (int k = 0; k <= hidx.Count; k++) merged.Add(hidx[(hm + k) % hidx.Count]);
                    for (int i = best; i < poly.Count; i++) merged.Add(poly[i]);
                    poly = merged;
                }
            }

            var tris = new List<Vector3>();
            var V = new List<int>(poly);
            int guard = 0;
            while (V.Count > 3 && guard++ < 10000)
            {
                bool clipped = false;
                for (int i = 0; i < V.Count; i++)
                {
                    int i0 = V[(i + V.Count - 1) % V.Count], i1 = V[i], i2 = V[(i + 1) % V.Count];
                    var a = pts[i0]; var b = pts[i1]; var c = pts[i2];
                    float cr = (b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x);
                    if (cr <= 1e-9f) continue; // reflex or degenerate
                    bool inside = false;
                    for (int j = 0; j < V.Count && !inside; j++)
                    {
                        int k = V[j];
                        if (k == i0 || k == i1 || k == i2) continue;
                        var p = pts[k];
                        if ((p - a).sqrMagnitude < 1e-10f || (p - b).sqrMagnitude < 1e-10f || (p - c).sqrMagnitude < 1e-10f) continue;
                        if (InTri(p, a, b, c)) inside = true;
                    }
                    if (inside) continue;
                    tris.Add(pts3[i0]); tris.Add(pts3[i1]); tris.Add(pts3[i2]);
                    V.RemoveAt(i); clipped = true; break;
                }
                if (!clipped)
                {
                    // degenerate leftovers: drop a collinear vertex, else fan
                    for (int i = 1; i < V.Count - 1; i++) { tris.Add(pts3[V[0]]); tris.Add(pts3[V[i]]); tris.Add(pts3[V[i + 1]]); }
                    V.Clear(); break;
                }
            }
            if (V.Count == 3) { tris.Add(pts3[V[0]]); tris.Add(pts3[V[1]]); tris.Add(pts3[V[2]]); }
            return tris;
        }

        static float MaxX(List<Vector3> h, System.Func<Vector3, Vector2> P) { float m = float.MinValue; foreach (var q in h) m = Mathf.Max(m, P(q).x); return m; }

        static bool InTri(Vector2 p, Vector2 a, Vector2 b, Vector2 c)
        {
            float d1 = (p.x - b.x) * (a.y - b.y) - (a.x - b.x) * (p.y - b.y);
            float d2 = (p.x - c.x) * (b.y - c.y) - (b.x - c.x) * (p.y - c.y);
            float d3 = (p.x - a.x) * (c.y - a.y) - (c.x - a.x) * (p.y - a.y);
            bool neg = (d1 < 0) || (d2 < 0) || (d3 < 0), pos = (d1 > 0) || (d2 > 0) || (d3 > 0);
            return !(neg && pos);
        }

        static bool CrossesRing(Vector2 p, Vector2 q, List<int> ring, List<Vector2> pts)
        {
            for (int i = 0; i < ring.Count; i++)
            {
                var a = pts[ring[i]]; var b = pts[ring[(i + 1) % ring.Count]];
                if ((a - p).sqrMagnitude < 1e-10f || (b - p).sqrMagnitude < 1e-10f || (a - q).sqrMagnitude < 1e-10f || (b - q).sqrMagnitude < 1e-10f) continue;
                if (SegX(p, q, a, b)) return true;
            }
            return false;
        }

        static bool SegX(Vector2 p1, Vector2 p2, Vector2 p3, Vector2 p4)
        {
            float d1 = Cr(p3, p4, p1), d2 = Cr(p3, p4, p2), d3 = Cr(p1, p2, p3), d4 = Cr(p1, p2, p4);
            return ((d1 > 0 && d2 < 0) || (d1 < 0 && d2 > 0)) && ((d3 > 0 && d4 < 0) || (d3 < 0 && d4 > 0));
        }
        static float Cr(Vector2 a, Vector2 b, Vector2 c) => (b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x);
    }
}
