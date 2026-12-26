mergeInto(LibraryManager.library, {
  EPViewer_RegisterAudioUnlock: function () {
    if (typeof window === "undefined") return;
    if (window.__epViewerAudioUnlock) return;
    window.__epViewerAudioUnlock = true;

    function audioContext() {
      if (typeof WEBAudio !== "undefined" && WEBAudio && WEBAudio.audioContext)
        return WEBAudio.audioContext;
      if (typeof Module !== "undefined" && Module && Module.WEBAudio && Module.WEBAudio.audioContext)
        return Module.WEBAudio.audioContext;
      return null;
    }

    function resume() {
      try {
        var ctx = audioContext();
        if (ctx && ctx.state === "suspended" && ctx.resume) ctx.resume();
      } catch (e) {}
    }

    document.addEventListener("pointerdown", resume, true);
    document.addEventListener("keydown", resume, true);
    document.addEventListener("mousedown", resume, true);
    document.addEventListener("touchstart", resume, true);
    window.addEventListener("pointerdown", resume, true);
    window.addEventListener("keydown", resume, true);
  }
});
