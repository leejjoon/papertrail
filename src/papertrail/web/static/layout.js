import { button, el, preference } from "./views.js";

// The reader is always present. A side with several panels becomes a tab group.
export const profiles = {
  research: {label: "Research", start: ["library", "outline"], end: ["chat", "answers"]},
  reader: {label: "Reader", start: ["outline", "library"], end: []},
  verify: {label: "Verify citations", start: ["answers", "manuscript"], end: []},
};
export const names = {
  library: "Library", outline: "Contents", reader: "Document", chat: "Chat", answers: "Answers",
  manuscript: "Manuscript",
};

export function createLayout(corpus, navigate) {
  const main = document.querySelector("main");
  const compact = document.querySelector("#compact");
  const modes = document.querySelector("#workspaces");
  const hosts = {reader: document.querySelector("#reader")};
  const grips = main.querySelectorAll(".grip");
  const sides = ["start", "end"];
  let state;
  const toggle = button("Hide sidebar", () => navigate({collapsed: !state.collapsed}), "toggle");
  toggle.setAttribute("aria-controls", "start");
  hosts.reader.prepend(toggle);
  const key = side => `papertrail.${corpus}.${state.mode}.${side}`;
  function size(side, value) {
    const width = main.clientWidth;
    const max = width * (profiles[state.mode].end.length ? 0.30 : 0.46);
    const min = side === "start" ? 212 : 270;
    const preferred = side === "end" ? 340 : state.start === "manuscript" ? 620 :
      state.mode === "verify" ? 410 : 268;
    const pixels = Math.round(Math.min(max, Math.max(min, value || preferred)));
    main.style.setProperty("--" + side, pixels + "px");
    const grip = main.querySelector(`[data-side="${side}"]`);
    grip.setAttribute("aria-valuemin", min);
    grip.setAttribute("aria-valuemax", Math.round(max));
    grip.setAttribute("aria-valuenow", pixels);
  }
  for (const grip of grips) {
    const side = grip.dataset.side;
    const sign = side === "start" ? 1 : -1;
    const width = () => document.getElementById(side).offsetWidth;
    const save = () => preference(key(side), width());
    function reset() {
      preference(key(side), null);
      size(side);
    }
    grip.setAttribute("role", "separator");
    grip.setAttribute("aria-orientation", "vertical");
    grip.setAttribute("aria-label", "Resize " + side + " panel");
    grip.title = "Drag or use arrow keys to resize. Double-click or press Home to reset.";
    grip.tabIndex = 0;
    grip.ondblclick = reset;
    grip.onkeydown = event => {
      if (event.key === "Home") reset();
      else if (["ArrowLeft", "ArrowRight"].includes(event.key)) {
        size(side, width() + sign * (event.key === "ArrowLeft" ? -16 : 16));
        save();
      } else return;
      event.preventDefault();
    };
    grip.onpointerdown = event => {
      const start = event.clientX;
      const original = width();
      grip.setPointerCapture(event.pointerId);
      grip.onpointermove = e => size(side, original + sign * (e.clientX - start));
      grip.onlostpointercapture = () => { grip.onpointermove = null; save(); };
    };
  }
  function choices(host, list, selected, click, labels) {
    // Keep keyboard focus when just the pressed state changes.
    if (host.dataset.choices !== list.join(",")) {
      host.dataset.choices = list.join(",");
      host.replaceChildren(...list.map(id => button(labels(id), () => click(id), "tab")));
    }
    [...host.children].forEach((tab, i) => tab.setAttribute("aria-pressed", String(list[i] === selected)));
  }
  function display(next) {
    state = next;
    const profile = profiles[state.mode];
    const panels = [...profile.start, "reader", ...profile.end];
    const single = main.clientWidth < (profile.end.length ? 1000 : 740);
    const active = panels.includes(state.panel) ? state.panel : "reader";
    const collapsed = !single && state.collapsed && !profile.end.length;
    const visible = single ? [active] : ["reader", !collapsed && state.start, state.end].filter(Boolean);
    choices(modes, Object.keys(profiles), state.mode, mode => navigate({mode}), id => profiles[id].label);
    choices(compact, panels, active, panel => navigate({panel}), id => names[id]);
    compact.hidden = !single;
    main.classList.toggle("two", !profile.end.length);
    main.classList.toggle("single", single || collapsed);
    toggle.hidden = single || !!profile.end.length;
    toggle.textContent = collapsed ? "Show sidebar" : "Hide sidebar";
    toggle.setAttribute("aria-expanded", String(!collapsed));
    hosts.reader.hidden = !visible.includes("reader");
    for (const side of sides) {
      const region = document.getElementById(side);
      const list = profile[side];
      const current = state[side];
      const stack = region.querySelector(".stack");
      region.hidden = !list.length || !visible.includes(current);
      main.querySelector(`[data-side="${side}"]`).hidden = single || region.hidden;
      const tabs = region.querySelector(".tabs");
      choices(tabs, list, current, panel => navigate({panel}), id => names[id]);
      tabs.hidden = single;
      for (const id of list) {
        if (!hosts[id]) {
          const panel = hosts[id] = el("section", "panel " + id);
          panel.setAttribute("aria-label", names[id]);
          panel.id = id;
        }
        if (hosts[id].parentNode !== stack) stack.append(hosts[id]);
      }
      for (const item of stack.children) item.hidden = item.id !== current;
      if (!single && !region.hidden) size(side, Number(preference(key(side))));
    }
    document.querySelector("#search").hidden = !profile.start.includes("library");
    return visible;
  }
  return {hosts, display};
}
