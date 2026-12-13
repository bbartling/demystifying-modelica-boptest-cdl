using UnityEngine;

namespace EPViewer
{
    /// <summary>
    /// Pixel scale for the IMGUI panels. Defaults are already larger than the original
    /// 96 dpi layout, and the factor grows with monitor DPI and window height so the
    /// thermostat card, replay controls and drone buttons stay readable. If the two
    /// panels would overlap, the scale shrinks to fit the window.
    /// </summary>
    public static class HudMetrics
    {
        public const float DesignScale = 1.5f;
        public const float DashboardWidth = 560f;
        public const float SideWidth = 440f;

        public static float Scale
        {
            get
            {
                float dpi = Screen.dpi > 1f ? Screen.dpi : 96f;
                float dpiScale = Mathf.Clamp(dpi / 96f, 1f, 2.25f);
                float heightScale = Mathf.Clamp(Screen.height / 1000f, 1f, 2.1f);
                float s = Mathf.Max(DesignScale, dpiScale, heightScale);
                float widthNeed = (DashboardWidth + SideWidth) * s + 48f;
                if (Screen.width > 1f && widthNeed > Screen.width)
                    s *= Screen.width / widthNeed;
                float heightNeed = 780f * s;
                if (Screen.height > 1f && heightNeed > Screen.height - 16f)
                    s *= (Screen.height - 16f) / heightNeed;
                return Mathf.Clamp(s, 1.2f, 2.25f);
            }
        }

        public static int Px(float designPixels) => Mathf.Max(1, Mathf.RoundToInt(designPixels * Scale));
    }
}
