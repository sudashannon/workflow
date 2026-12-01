// Work panel: ~/develop work roots as a herdr-app panel.
// Data: worktree-session cache (worktree-status.sh --json) + health reports, read via wsl.exe.
import { View, div, svg } from "gpui-kit";
import { v_flex, h_flex, Input, InputState, TextView } from "gpui-base";
import { exec, theme, panes, run } from "herdr";

const WSL = "Ubuntu-22.04";
const READ = [
  'c=$(ls -t "$HOME"/.cache/omp-worktree-session/list-*.json 2>/dev/null | head -1)',
  'echo "@@CACHE"; [ -n "$c" ] && stat -c %Y "$c" 2>/dev/null',
  'echo "@@WORKS"; [ -n "$c" ] && cat "$c" || echo "[]"',
  'echo "@@SWEEP"; head -60 "$HOME"/.local/state/worktree-disk-sweep/latest.md 2>/dev/null',
  'echo "@@HARDLINK"; head -30 "$HOME"/.local/state/hardlink-watch/latest.md 2>/dev/null',
  'true',
].join("; ");

const SCAN = 'PATH="/home/linuxbrew/.linuxbrew/bin:$HOME/.local/bin:$PATH" '
  + '"$HOME/.agents/skills/worktree-session/scripts/worktree-status.sh" --json --refresh';

const STATUS = (root) =>
  `cd ${JSON.stringify(root)} 2>/dev/null && python3 "$HOME/.agents/skills/worktree-session/scripts/worktree-disk.py" status . --max-gb 5 2>&1 | tail -12; true`;

function parseDisk(text) {
  const at = (text.match(/\.agent-tmp  total (\S+)/) || text.match(/\.agent-tmp budget: (\S+)/) || [, ""])[1];
  const total = (text.match(/total for this root: (\S+)/) || [, ""])[1];
  const verdict = (text.match(/verdict: (.+)/) || [, ""])[1];
  const stale = (text.match(/STALE/g) || []).length;
  const owned = (text.match(/root-owned leftovers: (\d+)/) || [, ""])[1];
  return { size: at, total, verdict: verdict.trim(), stale, owned };
}

function section(text, name) {
  const m = text.split("@@" + name)[1];
  return m ? m.split("@@")[0].trim() : "";
}

// Theme colors are #rrggbb; a trailing alpha byte is the only way to tint one.
const HEX6 = /^#[0-9a-fA-F]{6}$/;
function tint(color, alpha = "1f") {
  const value = String(color || "");
  return HEX6.test(value) ? `${value}${alpha}` : value || "transparent";
}

// What each work state means, in the theme's own status colors.
const STATE_COLOR = { active: "working", delivered: "done", paused: "idle", invalid: "blocked", "-": "dim" };
function stateColor(t, state) {
  return t[STATE_COLOR[String(state || "-")]] || t.dim || "#888888";
}

const STATE_ORDER = { active: 0, paused: 1, delivered: 2, invalid: 3, "-": 4 };
const SORTS = ["状态", "最近", "体积", "名称"];

function mb(text) {
  const m = /([\d.]+)\s*([KMGT])/i.exec(String(text || ""));
  if (!m) return 0;
  const v = parseFloat(m[1]);
  return v * ({ K: 1 / 1024, M: 1, G: 1024, T: 1024 * 1024 }[m[2].toUpperCase()] || 0);
}

function age(ts) {
  const s = Math.max(0, Math.round((Date.now() - ts) / 1000));
  return s < 60 ? `${s}s` : s < 3600 ? `${Math.round(s / 60)}m` : `${Math.round(s / 3600)}h`;
}

export default class WorkPanel extends View {
  init(_props, cx) {
    this._cx = cx;
    this.h = cx.focus_handle();
    this.rows = [];
    this.sel = 0;
    this.filter = "";
    this.mode = null;      // null | "cleanup" | "invalid"
    this.sort = 1;         // index into SORTS; 1 = 最近
    this.compact = null;   // null = 其他/无效紧凑；true = 全部紧凑；false = 全部卡片
    this.loading = true;
    this.error = null;
    this.updatedAt = 0;
    this.cacheAt = 0;
    this.rebuilding = false;
    this.rebuildError = null;
    this.autoTried = false;
    this.sweep = "";
    this.sweepMap = new Map();
    this.hardlink = "";
    this.doc = null;
    this.disk = new Map();
    this.diskSeq = 0;
    this.input = InputState.new({ placeholder: "过滤 works：名称 / 分支 / 状态 / 目标" });
    this.input.on("focus", () => { this.typing = true; });
    this.input.on("blur", () => { this.typing = false; });
    this.input.on("change", (_e, cx) => {
      this.filter = this.input.value();
      this.sel = 0;
      cx.notify();
    });
    this.refresh(cx);
    cx.timer.every(60000, (c) => this.refresh(c));
  }

  refresh(cx) {
    cx.spawn(async (c) => {
      try {
        await this.readInventory(c);
        await this.maybeAutoRebuild(c);
      } catch (error) {
        this.error = String(error?.message || error).slice(0, 120);
      }
      c.notify();
    });
  }

  async readInventory(c) {
      this.loading = true;
      c.notify();
      try {
        const r = await exec("wsl.exe", ["-d", WSL, "-e", "bash", "-lc", READ], { timeout: 120000 });
        const out = r.stdout || "";
        if (!out.includes("@@WORKS")) throw new Error(r.stderr || `wsl exit ${r.code}`);
        this.cacheAt = Number(section(out, "CACHE") || 0) * 1000 || 0;
        const parsed = JSON.parse(section(out, "WORKS") || "[]");
        this.rows = Array.isArray(parsed) ? parsed : [];
        const sweep = section(out, "SWEEP");
        this.sweep = (sweep.match(/合计可回收：\*\*([^*]+)\*\*/) || [, ""])[1] || "";
        const map = new Map();
        for (const m of sweep.matchAll(/^\|\s*`?([^`|\s]+)`?\s*\|\s*([\d.]+[MG])\s*\|/gm)) map.set(m[1], m[2]);
        this.sweepMap = map;
        const hard = section(out, "HARDLINK");
        this.hardlink = hard ? (/没有发现/.test(hard) ? "ok" : "!!") : "";
        this.error = null;
        this.updatedAt = Date.now();
      } catch (error) {
        const msg = String(error?.message || error);
        this.error = this.rows.length ? `refresh failed · 显示上次数据（${msg.slice(0, 40)}）` : msg;
      }
      this.loading = false;
      this.clamp();
      await this.fetchDisk(c, false);
  }

  // ---- filtering, sorting -------------------------------------------------

  isInvalid(w) {
    return String(w.state) === "invalid" || String(w.kind) === "invalid";
  }

  visible() {
    let rows = this.rows;
    if (this.mode === "cleanup") rows = rows.filter((w) => this.flag(w));
    else if (this.mode === "invalid") rows = rows.filter((w) => this.isInvalid(w));
    const q = this.filter.trim().toLowerCase();
    this.bodySearch = false;
    if (q) {
      const inLabel = (w) => [w.name, w.branch, w.state, w.kind]
        .filter(Boolean).join(" ").toLowerCase().includes(q);
      const labelled = rows.filter(inLabel);
      if (labelled.length) rows = labelled;
      else {
        this.bodySearch = true;
        rows = rows.filter((w) =>
          [w.goal, w.current, w.next].filter(Boolean).join(" ").toLowerCase().includes(q));
      }
    }
    const cmp = [
      (a, b) => (STATE_ORDER[a.state] ?? 9) - (STATE_ORDER[b.state] ?? 9) || String(a.name).localeCompare(String(b.name)),
      (a, b) => (a.idleDays ?? 9999) - (b.idleDays ?? 9999) || String(a.name).localeCompare(String(b.name)),
      (a, b) => mb(this.flag(b)) - mb(this.flag(a)) || String(a.name).localeCompare(String(b.name)),
      (a, b) => String(a.name).localeCompare(String(b.name)),
    ][this.sort];
    return rows.slice().sort(cmp);
  }

  clamp() {
    this.sel = Math.min(this.sel, Math.max(0, this.visible().length - 1));
  }

  diskFresh(root) {
    const hit = this.disk.get(root);
    return hit && !hit.loading && Date.now() - hit.fetchedAt < 600000;
  }

  async fetchDisk(cx, force) {
    const row = this.current();
    if (!row?.root) return;
    if (!force && this.diskFresh(row.root)) return;
    const hit = this.disk.get(row.root);
    if (hit?.loading && Date.now() - hit.fetchedAt < 30000) return;
    const seq = ++this.diskSeq;
    this.disk.set(row.root, { loading: true, fetchedAt: Date.now(), size: "", total: "", verdict: "", stale: 0, owned: "" });
    cx.notify();
    let info;
    try {
      const r = await exec("wsl.exe", ["-d", WSL, "-e", "bash", "-lc", STATUS(row.root)], { timeout: 180000 });
      info = parseDisk(r.stdout || "");
    } catch (error) {
      info = { size: "", total: "", verdict: String(error?.message || error), stale: 0, owned: "" };
    }
    if (seq === this.diskSeq) this.disk.set(row.root, { ...info, loading: false, fetchedAt: Date.now() });
  }

  loadDisk(cx, force) {
    cx.spawn(async (c) => {
      await this.fetchDisk(c, force);
      c.notify();
    });
  }

  current() {
    return this.visible()[this.sel] || null;
  }

  onKey(e, cx) {
    const k = e.key;
    const shift = Boolean(e.modifiers && e.modifiers.shift);
    const char = e.key_char || k;
    if (this.typing) {
      if (k === "escape") { this.typing = false; this.h.focus(); cx.stop_propagation(); cx.notify(); }
      return;
    }
    const n = this.visible().length;
    if (k === "j" || k === "down") this.sel = Math.min(n - 1, this.sel + 1);
    else if (k === "k" || k === "up") this.sel = Math.max(0, this.sel - 1);
    else if (k === "g" && !shift) this.sel = 0;
    else if (shift && k === "g") this.sel = Math.max(0, n - 1);
    else if (k === "r" && !shift) this.refresh(cx);
    else if (shift && k === "r") this.rebuild(cx);
    else if (k === "enter") this.openSession();
    else if (k === "f") this.focusTerminal();
    else if (k === "/") { this.input.focus(); }
    else if (k === "d") this.loadDisk(cx, true);
    else if (k === "s") { this.sort = (this.sort + 1) % SORTS.length; this.sel = 0; }
    else if (k === "z") { this.compact = this.compact === null ? true : this.compact === true ? false : null; }
    else if (k === "!" || char === "!") { this.mode = this.mode === "cleanup" ? null : "cleanup"; this.sel = 0; }
    else if (k === "i") { this.mode = this.mode === "invalid" ? null : "invalid"; this.sel = 0; }
    else if (k === "escape") {
      if (this.doc) { this.doc = null; cx.notify(); }
      else if (this.mode) { this.mode = null; this.sel = 0; }
      else if (this.filter) { this.input.clear(); this.filter = ""; this.sel = 0; }
      return void cx.stop_propagation();
    }
    else if (k === "h") { if (this.doc) { this.doc = null; cx.notify(); } return void cx.stop_propagation(); }
    else if (k === "o") this.openInTab();
    else return;
    cx.stop_propagation();
    this.loadDisk(cx);
    cx.notify();
  }

  // A cold scan is ~4 min (git status over every member checkout); exec caps at 10.
  async runScan() {
    try {
      const r = await exec("wsl.exe", ["-d", WSL, "-e", "bash", "-lc", `${SCAN} >/dev/null`], { timeout: 600000 });
      if (r.code !== 0) {
        this.rebuildError = String(r.stderr || `wsl exit ${r.code}`).trim().slice(0, 120) || "scan failed";
        return false;
      }
      this.rebuildError = null;
      return true;
    } catch (error) {
      this.rebuildError = String(error?.message || error).slice(0, 120);
      return false;
    }
  }

  async maybeAutoRebuild(c) {
    if (this.autoTried || !this.cacheAt) return;
    if (Date.now() - this.cacheAt < 86400000) return;
    this.autoTried = true;
    this.rebuilding = true;
    c.notify();
    const ok = await this.runScan();
    this.rebuilding = false;
    if (ok) await this.readInventory(c);
    c.notify();
  }

  rebuild(cx) {
    if (this.rebuilding) return;
    this.rebuilding = true;
    this.rebuildError = null;
    cx.notify();
    cx.spawn(async (c) => {
      const ok = await this.runScan();
      this.rebuilding = false;
      if (ok) await this.readInventory(c);
      c.notify();
    });
  }

  openSession() {
    const row = this.current();
    if (!row?.root) return;
    this.doc = { name: row.name, loading: true, md: "", error: null };
    const cx = this._cx;
    if (cx) {
      cx.spawn(async (c) => {
        try {
          // A cold WSL start can pass the 30 s default; the doc is small, so wait like the list does.
          // `cat` directly: no login shell, and the exit code tells a WSL failure from an empty file.
          const r = await exec("wsl.exe", ["-d", WSL, "-e", "cat", `${row.root}/SESSION.md`], { timeout: 120000 });
          const out = r.stdout || "";
          if (r.code !== 0 || out.includes("\u0000")) {
            throw new Error(String(r.stderr || out || `wsl cat exit ${r.code}`).slice(0, 200));
          }
          this.doc = { name: row.name, loading: false, md: out, error: null };
        } catch (error) {
          const msg = String(error?.message || error);
          this.doc = { name: row.name, loading: false, md: "",
            error: /took longer|timed? ?out/i.test(msg) ? "WSL 响应超时（2 分钟）· 按 enter 重试" : msg };
        }
        c.notify();
      });
    }
  }

  openInTab() {
    const row = this.current();
    if (!row?.root) return;
    run("tab.new", {
      folder: row.root,
      argv: ["glow", "-p", "SESSION.md"],
      name: `SESSION ${row.name}`.slice(0, 30),
      focus: true,
    });
  }

  focusTerminal() {
    const row = this.current();
    if (!row?.root) return;
    const hit = panes().find((p) => typeof p.cwd === "string" && p.cwd.startsWith(row.root));
    if (hit) run("pane.focus", { pane: hit.pane });
  }

  flag(w) {
    const sweep = this.sweepMap.get(w.name);
    if (sweep && sweep !== "0M") return sweep;
    const d = w?.root ? this.disk.get(w.root) : null;
    if (d && !d.loading && /NEEDS CLEANUP/i.test(d.verdict || "")) return d.size || "?";
    return null;
  }

  // pwd of every pane, so a card can say "this one is already open"
  openRoots() {
    try {
      return (panes() || []).map((p) => p && p.cwd).filter((c) => typeof c === "string");
    } catch (_e) {
      return [];
    }
  }

  isOpen(roots, root) {
    return Boolean(root) && roots.some((c) => c === root || c.startsWith(root + "/"));
  }

  // ---- atoms -------------------------------------------------------------

  dot(t, state, size = 8) {
    return div().flex_none().w(size).h(size).rounded_full().bg(stateColor(t, state));
  }

  chip(t, text, color, filled = true) {
    return h_flex().flex_none().px(6).py(1).rounded_full()
      .when(filled, (el) => el.bg(tint(color, "24")).border_1().border_color(tint(color, "55")))
      .child(div().text_size(9.5).font_weight(600).text_color(color).child(String(text)));
  }

  outline(t, text, color) {
    return h_flex().flex_none().px(6).py(1).rounded_full().border_1().border_color(tint(color, "88"))
      .child(div().text_size(9).text_color(color).child(String(text)));
  }

  kbd(t, text) {
    return div().flex_none().px(5).py(1).rounded(5).border_1().border_color(t.border)
      .bg(tint(t.raised ?? t.surface, "cc"))
      .child(div().text_size(9.5).text_color(t.muted).child(text));
  }

  group(t, label, color, count) {
    return h_flex().w_full().px(6).pt(8).pb(2).gap(6).items_center()
      .child(div().text_size(9.5).font_weight(600).text_color(color).child(label))
      .when(count != null, (el) => el.child(this.chip(t, count, color, false)))
      .child(div().flex_1().h(1).bg(tint(t.border, "99")));
  }

  // ---- list rows ---------------------------------------------------------

  metaOf(w) {
    const parts = [];
    if (w.kind && w.kind !== "work" && w.kind !== w.state) parts.push(w.kind);
    if (w.branch && w.branch !== "main" && w.branch !== "-") parts.push(String(w.branch));
    if (Number(w.idleDays) > 0) parts.push(`${w.idleDays}d`);
    if (Number(w.worktrees) > 1) parts.push(`${w.worktrees} wt`);
    return parts.join(" · ");
  }

  pick(w, i) {
    return (e, cx) => {
      this.sel = i;
      this.h.focus();
      this.loadDisk(cx);
      if (e.click_count === 2) {
        this._dbl = true;
        run("tab.new", { folder: w.root, name: `sh: ${w.name}`.slice(0, 28), focus: true });
      } else {
        this._dbl = false;
        cx.spawn(async (c) => {
          await c.sleep(260);
          if (!this._dbl) { this.openSession(); c.notify(); }
        });
      }
      cx.notify();
    };
  }

  card(w, i, t, flag, roots) {
    const on = i === this.sel;
    const sc = stateColor(t, w.state);
    const dirty = Number(w.dirty || 0);
    const meta = this.metaOf(w);
    return v_flex().id(`w-${i}`).w_full().px(10).py(8).gap(4).rounded(10)
      .border_1().border_color(on ? t.accent : tint(t.border, "cc"))
      .bg(on ? tint(t.selected ?? t.accent, "33") : tint(t.raised ?? t.surface, "cc"))
      .when(on, (el) => el.shadow_sm())
      .when(!on, (el) => el.hover((h) => h.bg(tint(t.hover ?? t.selected ?? t.accent, "22"))
        .border_color(tint(t.accent, "88"))))
      .cursor_pointer()
      .on_click(this.pick(w, i))
      // title: dot + name + size
      .child(h_flex().w_full().gap(8).items_center()
        .child(this.dot(t, w.state))
        .child(div().flex_1().truncate().text_size(12.5).font_weight(600)
          .text_color(t.foreground).child(String(w.name || "?")))
        .when(Boolean(flag), (el) => el.child(this.chip(t, `↺ ${flag}`, t.blocked ?? sc))))
      // meta: state + open + non-default facts + dirty
      .child(h_flex().w_full().pl(16).gap(6).items_center()
        .child(this.chip(t, w.state || "-", sc))
        .when(this.isOpen(roots, w.root), (el) => el.child(this.outline(t, "open", t.accent)))
        .when(Boolean(meta), (el) => el.child(div().flex_1().truncate().text_size(10).text_color(t.dim).child(meta)))
        .when(!meta, (el) => el.child(div().flex_1()))
        .when(dirty > 0, (el) => el.child(this.chip(t, `${dirty} dirty`, t.working ?? t.muted, false))))
      // goal or current, one line, behind an accent bar
      .when(Boolean(w.goal || w.current), (el) => el.child(h_flex().w_full().pl(16).gap(6).items_center()
        .child(div().flex_none().w(2).h(11).rounded(1).bg(tint(on ? t.accent : sc, "cc")))
        .child(div().flex_1().truncate().text_size(10.5)
          .text_color(on ? t.muted : t.dim).child(String(w.goal || w.current)))));
  }

  compactRow(w, i, t, flag, roots, dim) {
    const on = i === this.sel;
    const dirty = Number(w.dirty || 0);
    return h_flex().id(`w-${i}`).w_full().px(10).py(5).gap(8).items_center().rounded(8)
      .border_1().border_color(on ? t.accent : tint(t.border, "00"))
      .bg(on ? tint(t.selected ?? t.accent, "33") : tint(t.raised ?? t.surface, "00"))
      .when(dim, (el) => el.opacity(0.55))
      .cursor_pointer()
      .on_click(this.pick(w, i))
      .when(!on, (el) => el.hover((h) => h.bg(tint(t.hover ?? t.selected ?? t.accent, "1f"))))
      .child(this.dot(t, w.state, 6))
      .child(div().flex_1().truncate().text_size(11.5).text_color(dim ? t.muted : t.foreground).child(String(w.name || "?")))
      .when(this.isOpen(roots, w.root), (el) => el.child(this.outline(t, "open", t.accent)))
      .when(dim, (el) => el.child(this.chip(t, "invalid", t.blocked ?? t.muted, false)))
      .when(!dim && dirty > 0, (el) => el.child(this.chip(t, `${dirty} dirty`, t.working ?? t.muted, false)))
      .when(Boolean(flag), (el) => el.child(this.chip(t, `↺ ${flag}`, t.blocked ?? t.muted)));
  }

  skeleton(t) {
    const bar = (w, h) => div().flex_none().h(h).w(w).rounded(h / 2).bg(tint(t.border, "77"));
    return v_flex().w_full().gap(6).children([0, 1, 2].map((i) =>
      v_flex().w_full().px(10).py(9).gap(6).rounded(10).border_1().border_color(tint(t.border, "88"))
        .bg(tint(t.raised ?? t.surface, "88"))
        .child(h_flex().gap(8).items_center()
          .child(div().flex_none().w(8).h(8).rounded_full().bg(tint(t.border, "aa")))
          .child(bar("46%", 9)))
        .child(h_flex().pl(16).gap(6).items_center().child(bar("28%", 7)).child(bar("22%", 7)))
        .child(h_flex().pl(16).gap(6).items_center()
          .child(div().flex_none().w(2).h(11).rounded(1).bg(tint(t.accent, "66")))
          .child(bar(i === 2 ? "52%" : "74%", 7)))));
  }

  // ---- detail ------------------------------------------------------------

  field(t, label, text, color) {
    return v_flex().w_full().gap(2)
      .child(div().text_size(9.5).font_weight(600).text_color(t.muted).child(label))
      .child(div().text_size(11.5).text_color(color ?? t.foreground).child(String(text)));
  }

  link(t, id, label, hint, onClick) {
    return h_flex().id(id).w_full().px(6).py(4).gap(8).items_center().rounded(6)
      .cursor_pointer().border_1().border_color(tint(t.border, "00"))
      .hover((el) => el.bg(tint(t.hover ?? t.selected ?? t.accent, "22")).border_color(tint(t.border, "aa")))
      .on_click(onClick)
      .child(div().flex_1().truncate().text_size(11).text_color(t.muted).child(label))
      .when(Boolean(hint), (el) => el.child(div().flex_none().text_size(9.5).text_color(t.dim).child(hint)));
  }

  knowledge(t, w) {
    const notes = (w.notes || []).length;
    const sessions = (w.sessions || []).length;
    if (!notes && !sessions) return null;
    const openNotes = () => run("tab.new", {
      mod: "files-md", props: { folder: `${w.root}/notes` },
      name: `notes: ${w.name}`.slice(0, 28), focus: true,
    });
    const openSession = () => {
      const last = (w.sessions || [])[(w.sessions || []).length - 1];
      run("tab.new", {
        folder: w.root, argv: ["glow", "-p", String(last)],
        name: `SESSION ${w.name}`.slice(0, 30), focus: true,
      });
    };
    return h_flex().w_full().gap(8).items_center().py(2)
      .child(div().flex_none().text_size(9).font_weight(600).text_color(t.dim).child("知识"))
      .when(notes > 0, (el) => el.child(h_flex().flex_none().px(6).py(1).rounded_full().cursor_pointer()
        .border_1().border_color(tint(t.accent, "66")).on_click(openNotes)
        .child(div().text_size(9.5).text_color(t.accent).child(`${notes} notes`))))
      .when(sessions > 0, (el) => el.child(h_flex().flex_none().px(6).py(1).rounded_full().cursor_pointer()
        .border_1().border_color(tint(t.accent, "66")).on_click(openSession)
        .child(div().text_size(9.5).text_color(t.accent).child(`${sessions} sessions`))));
  }

  diskView(t, w) {
    const d = w?.root ? this.disk.get(w.root) : null;
    if (!d) {
      return v_flex().w_full().gap(3)
        .child(div().text_size(9).font_weight(600).text_color(t.dim).child("磁盘"))
        .child(div().text_size(11).text_color(t.muted).child("选中后自动读取…"));
    }
    if (d.loading) {
      return v_flex().w_full().gap(3)
        .child(div().text_size(9).font_weight(600).text_color(t.dim).child("磁盘"))
        .child(h_flex().gap(6).items_center()
          .child(this.dot(t, "active", 6))
          .child(div().text_size(11).text_color(t.muted).child("reading status…")));
    }
    const line1 = [d.size ? `.agent-tmp ${d.size}` : "", d.total ? `合计 ${d.total}` : ""].filter(Boolean).join(" · ");
    const bad = /NEEDS CLEANUP/i.test(d.verdict || "") || (d.owned ? Number(d.owned) > 0 : false);
    const detail = [d.stale ? `${d.stale} stale` : "", d.owned ? `${d.owned} root-owned` : ""]
      .filter(Boolean).join(" · ");
    return v_flex().w_full().gap(3)
      .child(div().text_size(9).font_weight(600).text_color(t.dim).child("磁盘"))
      .child(h_flex().w_full().gap(6).items_center()
        .child(this.chip(t, bad ? "NEEDS CLEANUP" : "ok", bad ? (t.blocked ?? t.dim) : (t.done ?? t.muted)))
        .child(div().flex_1().truncate().text_size(11).text_color(t.muted).child(line1 || "—")))
      .when(Boolean(detail), (el) => el.child(div().text_size(10).text_color(bad ? (t.blocked ?? t.muted) : t.dim).child(detail)));
  }

  detail(t) {
    const w = this.current();
    if (!w) return v_flex().p(12).child(div().text_size(11).text_color(t.dim).child("no work selected"));
    const members = (w.members || []).slice(0, 10).map((m) => {
      const dirty = Number(m.dirty || 0);
      const hint = [String(m.branch || "").slice(0, 20), dirty > 0 ? `${dirty}*` : ""]
        .filter(Boolean).join(" · ");
      return this.link(t, `m-${m.name}`, String(m.name || "?"), hint,
        () => run("tab.new", { mod: "files-md", props: { folder: m.path }, name: `files: ${m.name}`.slice(0, 28), focus: true }));
    });
    const head = [w.kind && w.kind !== w.state ? w.kind : "", w.state, w.branch && w.branch !== "-" ? w.branch : "", w.idleDays != null ? `${w.idleDays}d` : "", `${w.dirty ?? 0} dirty`,
      (w.worktrees ?? 0) > 0 ? `${w.worktrees} wt` : ""].filter(Boolean).join(" · ");
    const parts = [
      h_flex().w_full().gap(8).items_center()
        .child(this.dot(t, w.state, 9))
        .child(div().flex_1().truncate().text_size(13).font_weight(600).text_color(t.foreground).child(String(w.name || "")))
        .child(this.chip(t, w.state || "-", stateColor(t, w.state))),
      div().text_size(10).text_color(t.dim).child(head),
      w.root ? this.link(t, "open-root", "打开 work 目录", "files-md",
        () => run("tab.new", { mod: "files-md", props: { folder: w.root }, name: `files: ${w.name}`.slice(0, 28), focus: true })) : null,
      div().h(1).w_full().bg(tint(t.border, "99")),
      (w.error || this.isInvalid(w))
        ? this.field(t, "无效原因", String(w.error || w.next || "工作根校验失败").replace(/^工作根校验失败：/, ""), t.blocked ?? t.muted)
        : null,
      this.diskView(t, w),
      w.goal ? this.field(t, "目标", w.goal) : null,
      w.current ? this.field(t, "当前", w.current, t.muted) : null,
      w.next ? this.field(t, "下一步", w.next) : null,
      (w.members || []).length > 0
        ? v_flex().w_full().gap(1)
          .child(div().text_size(9).font_weight(600).text_color(t.dim).child(`成员 · ${(w.members || []).length}`))
          .children(members)
        : null,
      this.knowledge(t, w),
      div().flex_1(),
    ].filter(Boolean);
    return v_flex().id("detail").w_full().gap(8).p(12).min_h(0)
      .rounded(12).border_1().border_color(tint(t.border, "cc")).bg(tint(t.surface ?? t.raised, "b3"))
      .children(parts);
  }

  // ---- chrome ------------------------------------------------------------

  footer(t) {
    return h_flex().px(10).py(6).flex_none().gap(5).items_center()
      .border_t(1).border_color(tint(t.border, "cc")).bg(tint(t.raised ?? t.surface, "66"))
      .child(this.kbd(t, "j/k"))
      .child(this.kbd(t, "enter"))
      .child(this.kbd(t, "/"))
      .child(this.kbd(t, "!"))
      .child(this.kbd(t, "i"))
      .child(this.kbd(t, "z"))
      .child(this.kbd(t, "s"))
      .child(div().flex_1())
      .when(Boolean(this.sweep), (el) => el.child(div().flex_none().text_size(9.5).text_color(t.dim).child(`可回收 ${this.sweep}`)))
      .when(this.hardlink === "!!", (el) => el.child(div().flex_none().text_size(9.5).text_color(t.blocked ?? t.dim).child("· 硬链 !!")));
  }

  docView(t) {
    const d = this.doc;
    return v_flex().size_full().min_h(0).track_focus(this.h).on_key_down((e, cx) => this.onKey(e, cx))
      .child(h_flex().px(10).py(6).gap(6).items_center().border_b(1).border_color(tint(t.border, "cc"))
        .child(this.kbd(t, "esc"))
        .child(div().text_size(12).font_weight(600).text_color(t.foreground).child(String(d.name || "")))
        .child(this.chip(t, d.loading ? "loading" : "SESSION.md", t.accent, false))
        .child(div().flex_1()))
      .child(v_flex().flex_1().min_h(0).p(12)
        .child(v_flex().flex_1().min_h(0).p(12).rounded(12).border_1().border_color(tint(t.border, "cc"))
          .bg(tint(t.surface ?? t.raised, "99"))
          .when(d.error, (el) => el.child(div().text_size(11).text_color(t.blocked ?? t.muted).child(d.error)))
          .when(!d.error, (el) => el.child(TextView.markdown(`workdoc-${d.name}`, d.md || (d.loading ? "" : "(empty)"))
            .scrollable(true).selectable(true)))))
      .child(this.footer(t));
  }

  status(t) {
    const bits = [`${this.visible().length}/${this.rows.length}`];
    if (this.loading) bits.push("refreshing");
    if (this.cacheAt) bits.push(`清单 ${age(this.cacheAt)}`);
    else if (this.updatedAt) bits.push(age(this.updatedAt));
    if (this.mode === "cleanup") bits.push("只看待清理");
    if (this.mode === "invalid") bits.push("只看无效");
    if (this.bodySearch) bits.push("内容匹配");
    if (this.sort !== 1) bits.push(SORTS[this.sort]);
    if (this.compact === true) bits.push("紧凑");
    if (this.compact === false) bits.push("卡片");
    return bits.join(" · ");
  }

  render() {
    const t = theme();
    if (this.doc) return this.docView(t);
    const list = this.visible();
    const roots = this.openRoots();
    const entries = list.map((w, i) => ({ w, i, flag: this.flag(w) }));
    const flagged = entries.filter((e) => e.flag);
    const rest = entries.filter((e) => !e.flag);
    const invalid = rest.filter((e) => this.isInvalid(e.w));
    const others = rest.filter((e) => !this.isInvalid(e.w));
    const compactFor = (key) => (this.compact === true ? true : this.compact === false ? false : key !== "cleanup");

    const groups = [
      { key: "cleanup", label: "待清理", color: t.blocked ?? t.dim, rows: flagged },
      { key: "rest", label: flagged.length ? "其他" : "全部 works", color: t.dim, rows: others },
      { key: "invalid", label: "无效", color: t.blocked ?? t.dim, rows: invalid, dim: true },
    ].filter((g) => g.rows.length > 0);

    const body = [];
    if (entries.length === 0 && this.loading) body.push(this.skeleton(t));
    if (entries.length === 0 && !this.loading) {
      body.push(v_flex().p(14).gap(4)
        .child(div().text_size(11).text_color(t.muted).child(this.error ? "读取失败，按 r 重试" : "没有匹配的 work")));
    }
    for (const g of groups) {
      const compact = g.key === "invalid" ? true : compactFor(g.key);
      body.push(this.group(t, g.label, g.color, g.rows.length));
      for (const e of g.rows) {
        body.push(compact
          ? this.compactRow(e.w, e.i, t, e.flag, roots, Boolean(g.dim))
          : this.card(e.w, e.i, t, e.flag, roots));
      }
    }

    return v_flex().size_full().min_h(0).track_focus(this.h).on_key_down((e, cx) => this.onKey(e, cx))
      .bg(tint(t.canvas ?? t.background, "ff"))
      .child(h_flex().px(12).py(8).gap(8).items_center().border_b(1).border_color(tint(t.border, "cc"))
        .child(div().flex_none().text_size(13).font_weight(600).text_color(t.foreground).child("Works"))
        .child(div().flex_1().truncate().text_size(10).text_color(t.dim).child(this.status(t)))
        .when(this.rebuilding, (el) => el.child(this.chip(t, "重建清单…", t.accent, false)))
        .when(!this.rebuilding && this.cacheAt > 0 && Date.now() - this.cacheAt > 86400000,
          (el) => el.child(this.chip(t, "清单已旧", t.blocked ?? t.dim).cursor_pointer()
            .on_click((_e, cx) => this.rebuild(cx))))
        .when(!this.rebuilding && Boolean(this.rebuildError),
          (el) => el.child(this.chip(t, "重建失败", t.blocked ?? t.dim).cursor_pointer()
            .on_click((_e, cx) => this.rebuild(cx))))
        .when(flagged.length > 0, (el) => el.child(this.chip(t, `待清理 ${flagged.length}`, t.blocked ?? t.dim)))
        .when(this.error, (el) => el.child(this.chip(t, "stale", t.blocked ?? t.dim))))
      .child(h_flex().mx(8).mt(8).mb(2).px(8).h(28).gap(6).items_center().rounded(8)
        .bg(tint(t.input ?? t.raised, "cc")).border_1().border_color(tint(t.border, "cc"))
        .child(svg("mods/work-panel/search.svg").size(12).flex_none().text_color(t.dim))
        .child(Input.new(this.input).h_full().text_size(11.5)))
      .child(v_flex().flex_1().min_h(0).gap(0)
        .child(v_flex().flex_1().min_h(0).px(8).py(2).gap(4).overflow_y_scrollbar().children(body))
        .child(div().h(1).flex_none().bg(tint(t.border, "cc")))
        .child(v_flex().h(400).flex_none().min_h(0).px(8).py(8).overflow_y_scrollbar().children([this.detail(t)])))
      .child(this.footer(t));
  }
}
