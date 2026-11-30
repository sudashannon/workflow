// Work panel: ~/develop work roots as a herdr-app panel.
// Data: worktree-session cache (worktree-status.sh --json) + health reports, read via wsl.exe.
import { View, div, svg } from "gpui-kit";
import { v_flex, h_flex, Input, InputState, TextView } from "gpui-base";
import { exec, theme, panes, run } from "herdr";

const WSL = "Ubuntu-22.04";
const READ = [
  'c=$(ls -t "$HOME"/.cache/omp-worktree-session/list-*.json 2>/dev/null | head -1)',
  'echo "@@WORKS"; [ -n "$c" ] && cat "$c" || echo "[]"',
  'echo "@@SWEEP"; head -60 "$HOME"/.local/state/worktree-disk-sweep/latest.md 2>/dev/null',
  'echo "@@HARDLINK"; head -30 "$HOME"/.local/state/hardlink-watch/latest.md 2>/dev/null',
  'true',
].join("; ");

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

export default class WorkPanel extends View {
  init(_props, cx) {
    this._cx = cx;
    this.h = cx.focus_handle();
    this.rows = [];
    this.sel = 0;
    this.filter = "";
    this.loading = true;
    this.error = null;
    this.updatedAt = 0;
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
      this.loading = true;
      c.notify();
      try {
        const r = await exec("wsl.exe", ["-d", WSL, "-e", "bash", "-lc", READ], { timeout: 120000 });
        const out = r.stdout || "";
        if (!out.includes("@@WORKS")) throw new Error(r.stderr || `wsl exit ${r.code}`);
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
      c.notify();
    });
  }

  visible() {
    const q = this.filter.trim().toLowerCase();
    this.bodySearch = false;
    if (!q) return this.rows;
    const inLabel = (w) => [w.name, w.branch, w.state, w.kind]
      .filter(Boolean).join(" ").toLowerCase().includes(q);
    const labelled = this.rows.filter(inLabel);
    if (labelled.length) return labelled;
    this.bodySearch = true;
    return this.rows.filter((w) =>
      [w.goal, w.current, w.next].filter(Boolean).join(" ").toLowerCase().includes(q));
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
    if (this.typing) {
      if (k === "escape") { this.typing = false; this.h.focus(); cx.stop_propagation(); cx.notify(); }
      return;
    }
    const n = this.visible().length;
    if (k === "j" || k === "down") this.sel = Math.min(n - 1, this.sel + 1);
    else if (k === "k" || k === "up") this.sel = Math.max(0, this.sel - 1);
    else if (k === "g") this.sel = 0;
    else if (k === "G") this.sel = Math.max(0, n - 1);
    else if (k === "r") this.refresh(cx);
    else if (k === "enter") this.openSession();
    else if (k === "f") this.focusTerminal();
    else if (k === "/") { this.input.focus(); }
    else if (k === "d") this.loadDisk(cx, true);
    else if (k === "escape" || k === "h") { if (this.doc) { this.doc = null; cx.notify(); } return void cx.stop_propagation(); }
    else if (k === "o") this.openInTab();
    else return;
    cx.stop_propagation();
    this.loadDisk(cx);
    cx.notify();
  }

  openSession() {
    const row = this.current();
    if (!row?.root) return;
    this.doc = { name: row.name, loading: true, md: "", error: null };
    const cx = this._cx;
    if (cx) {
      cx.spawn(async (c) => {
        try {
          const r = await exec("wsl.exe", ["-d", WSL, "-e", "bash", "-lc", `cat ${JSON.stringify(row.root + "/SESSION.md")}`]);
          this.doc = { name: row.name, loading: false, md: r.stdout || "", error: null };
        } catch (error) {
          this.doc = { name: row.name, loading: false, md: "", error: String(error?.message || error) };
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

  // ---- atoms -------------------------------------------------------------

  dot(t, state, size = 8) {
    return div().flex_none().w(size).h(size).rounded_full().bg(stateColor(t, state));
  }

  chip(t, text, color, filled = true) {
    return h_flex().flex_none().px(6).py(1).rounded_full()
      .when(filled, (el) => el.bg(tint(color, "24")).border_1().border_color(tint(color, "55")))
      .child(div().text_size(9.5).font_weight(600).text_color(color).child(String(text)));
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

  // ---- list --------------------------------------------------------------

  card(w, i, t, flag) {
    const on = i === this.sel;
    const sc = stateColor(t, w.state);
    const dirty = Number(w.dirty || 0);
    const meta = [w.kind, w.branch, `${w.idleDays ?? 0}d`, `${w.worktrees ?? 0} wt`]
      .filter(Boolean).join(" · ");
    return v_flex().id(`w-${i}`).w_full().px(10).py(8).gap(4).rounded(10)
      .border_1().border_color(on ? t.accent : tint(t.border, "cc"))
      .bg(on ? tint(t.selected ?? t.accent, "33") : tint(t.raised ?? t.surface, "cc"))
      .when(on, (el) => el.shadow_sm())
      .when(!on, (el) => el.hover((h) => h.bg(tint(t.hover ?? t.selected ?? t.accent, "22"))
        .border_color(tint(t.accent, "88"))))
      .cursor_pointer()
      .on_click((e, cx) => {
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
      })
      // title: dot + name + size
      .child(h_flex().w_full().gap(8).items_center()
        .child(this.dot(t, w.state))
        .child(div().flex_1().truncate().text_size(12.5).font_weight(600)
          .text_color(t.foreground).child(String(w.name || "?")))
        .when(Boolean(flag), (el) => el.child(this.chip(t, flag, t.blocked ?? sc))))
      // meta: state + kind/branch + counters
      .child(h_flex().w_full().pl(16).gap(6).items_center()
        .child(this.chip(t, w.state || "-", sc))
        .child(div().flex_1().truncate().text_size(10).text_color(t.dim).child(meta))
        .when(dirty > 0, (el) => el.child(this.chip(t, `${dirty} dirty`, t.working ?? t.muted, false))))
      // goal or current, one line, with an accent bar like the concept
      .when(Boolean(w.goal || w.current), (el) => el.child(h_flex().w_full().pl(16).gap(6).items_center()
        .child(div().flex_none().w(2).h(11).rounded(1).bg(tint(on ? t.accent : sc, "cc")))
        .child(div().flex_1().truncate().text_size(10.5)
          .text_color(on ? t.muted : t.dim).child(String(w.goal || w.current)))));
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
      .child(h_flex().gap(6).items_center()
        .child(this.chip(t, bad ? "NEEDS CLEANUP" : "ok", bad ? (t.blocked ?? t.dim) : (t.done ?? t.muted)))
        .child(div().text_size(11).text_color(t.muted).child(line1 || "—")))
      .when(Boolean(detail), (el) => el.child(div().text_size(10).text_color(bad ? (t.blocked ?? t.muted) : t.dim).child(detail)));
  }

  detail(t) {
    const w = this.current();
    if (!w) return v_flex().p(12).child(div().text_size(11).text_color(t.dim).child("no work selected"));
    const members = (w.members || []).slice(0, 10).map((m) =>
      this.link(t, `m-${m.name}`, String(m.name || "?"), String(m.branch || "").slice(0, 22),
        () => run("tab.new", { mod: "files-md", props: { folder: m.path }, name: `files: ${m.name}`.slice(0, 28), focus: true })));
    const head = [w.kind, w.state, w.branch, `${w.idleDays ?? 0}d`, `${w.dirty ?? 0}*`, `${w.worktrees ?? 0} wt`]
      .filter(Boolean).join(" · ");
    const parts = [
      h_flex().w_full().gap(8).items_center()
        .child(this.dot(t, w.state, 9))
        .child(div().flex_1().truncate().text_size(13).font_weight(600).text_color(t.foreground).child(String(w.name || "")))
        .child(this.chip(t, w.state || "-", stateColor(t, w.state))),
      div().text_size(10).text_color(t.dim).child(head),
      w.root ? this.link(t, "open-root", "打开 work 目录", "files-md",
        () => run("tab.new", { mod: "files-md", props: { folder: w.root }, name: `files: ${w.name}`.slice(0, 28), focus: true })) : null,
      div().h(1).w_full().bg(tint(t.border, "99")),
      this.diskView(t, w),
      w.goal ? this.field(t, "目标", w.goal) : null,
      w.current ? this.field(t, "当前", w.current, t.foreground) : null,
      w.next ? this.field(t, "下一步", w.next) : null,
      (w.members || []).length > 0
        ? v_flex().w_full().gap(1)
          .child(div().text_size(9).font_weight(600).text_color(t.dim).child(`成员 · ${(w.members || []).length}`))
          .children(members)
        : null,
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

  render() {
    const t = theme();
    if (this.doc) return this.docView(t);
    const list = this.visible();
    const entries = list.map((w, i) => ({ w, i, flag: this.flag(w) }));
    const flagged = entries.filter((e) => e.flag);
    const rest = entries.filter((e) => !e.flag);
    const status = this.error
      ? `error: ${this.error}`
      : `${list.length}/${this.rows.length}${this.loading ? " · refreshing" : ""}${this.bodySearch ? " · 内容匹配" : ""}`;
    return v_flex().size_full().min_h(0).track_focus(this.h).on_key_down((e, cx) => this.onKey(e, cx))
      .bg(tint(t.canvas ?? t.background, "ff"))
      // header
      .child(h_flex().px(12).py(8).gap(8).items_center().border_b(1).border_color(tint(t.border, "cc"))
        .child(div().text_size(13).font_weight(600).text_color(t.foreground).child("Works"))
        .child(div().flex_1().truncate().text_size(10).text_color(t.dim).child(status))
        .when(flagged.length > 0, (el) => el.child(this.chip(t, `待清理 ${flagged.length}`, t.blocked ?? t.dim)))
        .when(this.error, (el) => el.child(this.chip(t, "stale", t.blocked ?? t.dim))))
      // search
      .child(h_flex().mx(8).mt(8).mb(2).px(8).h(28).gap(6).items_center().rounded(8)
        .bg(tint(t.input ?? t.raised, "cc")).border_1().border_color(tint(t.border, "cc"))
        .child(svg("mods/work-panel/search.svg").size(12).flex_none().text_color(t.dim))
        .child(Input.new(this.input).h_full().text_size(11.5)))
      // list + detail
      .child(v_flex().flex_1().min_h(0).gap(0)
        .child(v_flex().flex_1().min_h(0).px(8).py(2).gap(6).overflow_y_scrollbar()
          .when(entries.length === 0 && this.loading, (el) => el.child(this.skeleton(t)))
          .when(entries.length === 0 && !this.loading, (el) => el.child(v_flex().p(14).gap(4)
            .child(div().text_size(11).text_color(t.muted).child(this.error ? "读取失败，按 r 重试" : "没有匹配的 work")))
          )
          .when(flagged.length > 0, (el) => el.child(this.group(t, "待清理", t.blocked ?? t.dim, flagged.length)))
          .children(flagged.map((e) => this.card(e.w, e.i, t, e.flag)))
          .when(rest.length > 0, (el) => el.child(this.group(t, flagged.length > 0 ? "其他" : "全部 works", t.dim, rest.length)))
          .children(rest.map((e) => this.card(e.w, e.i, t, null))))
        .child(div().h(1).flex_none().bg(tint(t.border, "cc")))
        .child(v_flex().h(400).flex_none().min_h(0).px(8).py(8).overflow_y_scrollbar().children([this.detail(t)])))
      .child(this.footer(t));
  }
}
