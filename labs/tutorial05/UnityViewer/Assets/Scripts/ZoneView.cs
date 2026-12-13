using System.Collections.Generic;
using UnityEngine;

namespace EPViewer
{
    /// <summary>One EnergyPlus thermal zone and its surfaces.</summary>
    public class ZoneView : MonoBehaviour
    {
        public string zoneName;
        public int resultIndex = -1;
        public float minY;
        public readonly List<SurfaceView> surfaces = new List<SurfaceView>();
        public float lastTemp = float.NaN;

        static readonly Color Wall = new Color(0.92f, 0.92f, 0.9f), Glass = new Color(0.55f, 0.8f, 1f);

        /// <summary>Colour by zone air temperature: floors full colour, walls and roof tinted, glass left clear.</summary>
        public void SetZoneTemp(float t, bool highlight)
        {
            lastTemp = t;
            var c = TempColors.For(t);
            if (highlight) c = Color.Lerp(c, Color.white, 0.4f);
            foreach (var s in surfaces)
            {
                if (s.IsGlass) s.SetColor(Glass);
                else if (s.surfaceType == "Floor") s.SetColor(c);
                else s.SetColor(Color.Lerp(c, Wall, 0.5f));
            }
        }
    }
}
