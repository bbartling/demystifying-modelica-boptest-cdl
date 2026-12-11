using UnityEngine;

namespace EPViewer
{
    /// <summary>Frames the camera on the building once it is loaded at Play.</summary>
    public class ViewerBootstrap : MonoBehaviour
    {
        public CameraRig rig;
        void Start()
        {
            var loader = GetComponent<BuildingLoader>();
            if (rig && loader && loader.zones.Count > 0) rig.Frame(loader.bounds);
        }
    }
}
