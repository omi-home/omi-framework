import { ICON } from "../model/labels.js";
export function chromeHtml(state) {
  return `
  <div class="shell" id="shell">
  <nav class="side" aria-label="View">
    <button class="brand" id="toggle" aria-label="Toggle sidebar" aria-expanded="true"><span class="mark">o</span><span class="name"><b>omi-board</b><span id="project"></span></span></button>
    <a class="tab" data-view="kanban" href="#" title="Kanban (1)">${ICON.kanban}<span class="lbl">Kanban</span><kbd>1</kbd></a>
    <a class="tab" data-view="hierarchy" href="#view=hierarchy" title="Hierarchy (2)">${ICON.hier}<span class="lbl">Hierarchy</span><kbd>2</kbd></a>
    <a class="tab" data-view="docs" href="#view=docs" title="Docs (3)">${ICON.doc}<span class="lbl">Docs</span><kbd>3</kbd></a>
    <a class="tab" data-view="findings" href="#view=findings" title="Findings (5)">${ICON.flag}<span class="lbl"><span class="lt"><span class="txt">Findings</span><span class="badge" id="findings-count"></span></span></span><kbd>5</kbd></a>
    <a class="tab" data-view="feedback" href="#view=feedback" title="Feedback (6)">${ICON.bug}<span class="lbl"><span class="lt"><span class="txt">Feedback</span><span class="badge" id="feedback-count"></span></span></span><kbd>6</kbd></a>
    <a class="tab" data-view="settings" href="#view=settings" title="Settings (4)">${ICON.gear}<span class="lbl">Settings</span><kbd>4</kbd></a>
    <div class="live off" id="live" title="Server-sent events"><span class="dot"></span><span class="lbl" id="liveTxt">Offline</span></div>
  </nav>
  <div class="right">
  <header class="topbar">
    <select class="filter repo" id="f-repo" aria-label="Repo"></select>
    <label class="search">${ICON.search}<input id="q" placeholder="Search key or title" aria-label="Search"><kbd>/</kbd></label>
    <span></span>
  </header>
  <div class="main">
    <main class="content" id="content"></main>
    <aside class="rail" aria-label="Quota, activity and history">
      <div class="rtabs" role="tablist" aria-label="Rail">
        <button role="tab" id="rt-quota" aria-controls="quota" data-rtab="quota">Quota</button>
        <button role="tab" id="rt-activity" aria-controls="rail-act" data-rtab="activity">Activity</button>
        <button role="tab" id="rt-history" aria-controls="rail-hist" data-rtab="history">History</button>
      </div>
      <ul class="qbody" id="quota" role="tabpanel" aria-labelledby="rt-quota"><li class="faint qmsg">Loading quota…</li></ul>
      <div class="rbody" id="rail-act" role="tabpanel" aria-labelledby="rt-activity"><ul class="events" id="events"></ul></div>
      <div class="rbody" id="rail-hist" role="tabpanel" aria-labelledby="rt-history"></div>
    </aside>
  </div>
  <section class="squadbar" id="strip" aria-label="Squad"></section>
  </div>
  </div>
  <div class="tip" id="tip" role="tooltip"></div>
  <div class="scrim" id="scrim"></div>
  <aside class="panel" id="panel" aria-label="Item detail"></aside>`;
}
