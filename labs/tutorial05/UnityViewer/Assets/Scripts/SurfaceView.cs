using UnityEngine;

namespace EPViewer
{
    /// <summary>One EnergyPlus surface (wall, floor, roof, ceiling, window or door) as a mesh.</summary>
    public class SurfaceView : MonoBehaviour
    {
        public string surfaceName;
        public string surfaceType;
        public ZoneView zone;
        public int resultIndex = -1;
        public Renderer rend;
        public float lastTemp = float.NaN;
        MaterialPropertyBlock mpb;

        public bool IsGlass => surfaceType == "Window";
        public bool IsRoofOrCeiling => surfaceType == "Roof" || surfaceType == "Ceiling";

        public void SetColor(Color c)
        {
            if (!rend) return;
            if (IsGlass) c.a = 0.45f;
            mpb ??= new MaterialPropertyBlock();
            mpb.SetColor("_BaseColor", c);
            rend.SetPropertyBlock(mpb);
        }
    }
}
