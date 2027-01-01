"""Instrument the temporary test copy only. Never load this in an active profile."""


def instrument(items, lead):
    if lead not in (120, 420, "slice"):
        raise ValueError
    src = items["worker.js"].decode()
    if src.count("until - 120") != 2 or src.count("w.requested = Date.now();") != 1:
        raise ValueError("worker changed")
    src = src.replace("until - 120", "until - " + str(120 if lead == "slice" else lead))
    src = src.replace(
        "w.requested = Date.now();",
        """w.requested = Date.now();
  if (w.busy) {
    setTimeout(() => {
      const at=Date.now();
      const max=performance.now()+800;
      while(Date.now()<w.open+2000 && performance.now()<max) {}
      chrome.storage.session.set({stall:[at, Date.now()]});
    },Math.max(0,w.open+w.busy-Date.now()));
  }""",
    )
    if lead == "slice":
        start = src.index("    setTimeout(() => {\n      const at=Date.now();")
        end = src.index("    },Math.max(0,w.open+w.busy-Date.now()));", start)
        src = (
            src[:start]
            + """    setTimeout(async () => {
      const at=Date.now();
      let spent=0, chunks=0;
      const goal=2000-w.busy;
      while(spent<goal){
        const t=performance.now(), target=Math.min(16,goal-spent);
        while(performance.now()-t<target){}
        spent+=performance.now()-t;
        chunks++;
        if(spent<goal)await new Promise(resolve=>setTimeout(resolve,0));
      }
      await chrome.storage.session.set({stall:[at,Date.now(),spent,chunks]});
"""
            + src[end:]
        )
    return {**items, "worker.js": src.encode()}
