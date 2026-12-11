using UnityEngine;

namespace EPViewer
{
    /// <summary>Frames the camera on the building once it is loaded at Play (in WebGL the load finishes after a download).</summary>
    public class ViewerBootstrap : MonoBehaviour
    {
        public CameraRig rig;
        void Start()
        {
            var loader = GetComponent<BuildingLoader>();
            if (!rig || !loader) return;
            if (loader.zones.Count > 0) rig.Frame(loader.bounds);
            else loader.Built += () => rig.Frame(loader.bounds);
        }
    }
}
