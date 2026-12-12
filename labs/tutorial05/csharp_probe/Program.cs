// Lesson 05 OpenStudio C# probe: load the Lesson 01 house.osm with the OpenStudio SDK's
// C# bindings (NuGet package "OpenStudio"), list its thermal zones and surfaces, and
// translate it to an EnergyPlus IDF. This is the same SDK a Unity front end would call.
using System;
using OpenStudio;

class Program
{
    // walk up from the build folder to labs/, then labs/tutorial01/openstudio/house/house.osm
    static string FindHouse()
    {
        for (var d = new System.IO.DirectoryInfo(AppContext.BaseDirectory); d != null; d = d.Parent)
        {
            var p = System.IO.Path.Combine(d.FullName, "tutorial01", "openstudio", "house", "house.osm");
            if (System.IO.File.Exists(p)) return p;
        }
        return "house.osm";
    }

    static int Main(string[] args)
    {
        string osm = args.Length > 0 ? args[0] : FindHouse();
        Console.WriteLine("OpenStudio " + OpenStudioUtilitiesCore.openStudioLongVersion());
        var vt = new VersionTranslator();
        var loaded = vt.loadModel(OpenStudioUtilitiesCore.toPath(osm));
        if (!loaded.is_initialized()) { Console.Error.WriteLine("Could not load " + osm); return 1; }
        Model model = loaded.get();
        var zones = model.getThermalZones();
        Console.WriteLine($"Thermal zones: {zones.Count}");
        foreach (ThermalZone z in zones)
        {
            double area = z.floorArea();
            int nsurf = 0;
            foreach (Space s in z.spaces()) nsurf += s.surfaces.Count;
            Console.WriteLine($"  {z.nameString()}  floor area {area:0.0} m2, {nsurf} surfaces");
        }
        var ft = new OpenStudio.EnergyPlusForwardTranslator();
        Workspace ws = ft.translateModel(model);
        Console.WriteLine($"Translated to IDF: {ws.objects().Count} objects, {ft.errors().Count} errors, {ft.warnings().Count} warnings");
        return ft.errors().Count == 0 ? 0 : 1;
    }
}
