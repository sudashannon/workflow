// Work panel: ~/develop work roots as a herdr-app panel.
// Data: worktree-session cache (worktree-status.sh --json) + health reports, read via wsl.exe.
import { View, div } from "gpui-kit";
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
    this.input = InputState.new({ placeholder: "filter works" });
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

  row(w, i, t, flag) {
    const meta = [String(w.state || "-"), `${w.idleDays ?? 0}d`, `${w.dirty ?? 0}*`, `${w.worktrees ?? 0}w`].join(" · ");
    const on = i === this.sel;
    return h_flex().id(`w-${i}`).w_full().px(8).py(2).gap(6).items_center().rounded(4)
      .when(on, (el) => el.bg(t.selected))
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
      .child(div().flex_none().child(String(w.name || "?")))
      .child(div().flex_none().text_size(11).text_color(on ? t.foreground : t.dim).child(meta))
      .child(div().flex_1().text_size(11).text_color(t.muted).truncate().child(String(w.goal || "")))
      .when(Boolean(flag), (el) => el.child(div().flex_none().text_size(10).text_color(t.blocked ?? t.dim).child(flag)));
  }

  field(t, label, text) {
    return v_flex().gap(2)
      .child(div().text_size(10).text_color(t.dim).child(label))
      .child(div().text_size(11.5).text_color(t.muted).child(String(text)));
  }

  detail(t) {
    const w = this.current();
    if (!w) return v_flex().p(10).child(div().text_color(t.dim).child("no work selected"));
    const members = (w.members || []).slice(0, 10).map((m) =>
      h_flex().id(`m-${m.name}`).gap(6).items_center().text_size(11).rounded(4).cursor_pointer()
        .hover((el) => el.bg(t.hover ?? t.selected))
        .on_click(() => run("tab.new", { mod: "files-md", props: { folder: m.path }, name: `files: ${m.name}`.slice(0, 28), focus: true }))
        .child(div().text_color(t.muted).child(String(m.name || "?")))
        .child(div().text_color(t.dim).child(String(m.branch || "").slice(0, 26)))
        .child(div().flex_1())
        .child(div().text_color((m.dirty ?? 0) > 0 ? (t.blocked ?? t.dim) : t.dim).child(`${m.dirty ?? 0}*`)));
    const head = div().text_size(11).text_color(t.dim)
      .child([w.kind, w.state, w.branch, `${w.idleDays ?? 0}d`, `${w.dirty ?? 0} dirty`, `${w.worktrees ?? 0} wt`]
        .filter(Boolean).join(" · "));
    const parts = [
      div().font_semibold().truncate().child(String(w.name || "")),
      head,
      w.root ? h_flex().id("open-root").gap(6).items_center().text_size(11).rounded(4).cursor_pointer()
        .hover((el) => el.bg(t.hover ?? t.selected))
        .on_click(() => run("tab.new", { mod: "files-md", props: { folder: w.root }, name: `files: ${w.name}`.slice(0, 28), focus: true }))
        .child(div().text_color(t.muted).child("打开 work 目录")) : null,
      this.diskView(t, w),
      w.goal ? this.field(t, "目标", w.goal) : null,
      w.current ? this.field(t, "当前", w.current) : null,
      w.next ? this.field(t, "下一步", w.next) : null,
      (w.members || []).length > 0
        ? v_flex().gap(2).child(div().text_size(10).text_color(t.dim).child("成员")).children(members)
        : null,
      div().flex_1(),
    ].filter(Boolean);
    return v_flex().id("detail").gap(6).p(10).min_h(0).children(parts);
  }

  diskView(t, w) {
    const d = w?.root ? this.disk.get(w.root) : null;
    if (!d) return v_flex().gap(2)
      .child(div().text_size(10).text_color(t.dim).child("磁盘"))
      .child(div().text_size(11).text_color(t.muted).child("选中后自动读取…"));
    if (d.loading) return v_flex().gap(2)
      .child(div().text_size(10).text_color(t.dim).child("磁盘"))
      .child(div().text_size(11).text_color(t.muted).child("reading status…"));
    const line1 = [d.size ? `.agent-tmp ${d.size}` : "", d.total ? `合计 ${d.total}` : ""].filter(Boolean).join(" · ");
    const bad = /NEEDS CLEANUP/i.test(d.verdict || "") || (d.owned ? Number(d.owned) > 0 : false);
    return v_flex().gap(2)
      .child(div().text_size(10).text_color(t.dim).child("磁盘"))
      .child(div().text_size(11).text_color(t.muted).child(line1 || "—"))
      .child(div().text_size(11).text_color(bad ? (t.blocked ?? t.muted) : t.dim)
        .child([d.verdict || "", d.stale ? `${d.stale} stale` : "", d.owned ? `${d.owned} root-owned` : ""].filter(Boolean).join(" · ")));
  }

  bar(t, text) {
    return h_flex().px(10).py(4).flex_none().gap(10).items_center().border_t(1).border_color(t.border)
      .text_size(10).text_color(t.dim).child(text);
  }

  render() {
    const t = theme();
    const list = this.visible();
    const entries = list.map((w, i) => ({ w, i, flag: this.flag(w) }));
    const flagged = entries.filter((e) => e.flag);
    const rest = entries.filter((e) => !e.flag);
    const health = [this.sweep ? `可回收 ${this.sweep}` : "", this.hardlink ? `硬链接 ${this.hardlink}` : ""].filter(Boolean).join(" · ");
    const status = this.error
      ? `error: ${this.error}`
      : `${list.length}/${this.rows.length} works · ${this.updatedAt ? new Date(this.updatedAt).toLocaleTimeString() : "…"}${this.loading ? " · refreshing" : ""}${this.bodySearch ? " · 内容匹配" : ""}`;
    if (this.doc) {
      const d = this.doc;
      return v_flex().size_full().min_h(0).track_focus(this.h).on_key_down((e, cx) => this.onKey(e, cx))
        .child(h_flex().px(10).py(5).gap(8).items_center().border_b(1).border_color(t.border).text_size(11).text_color(t.muted)
          .child(div().font_semibold().child(String(d.name || "")))
          .child(div().text_color(t.dim).child(d.loading ? "loading md…" : "SESSION.md"))
          .child(div().flex_1())
          .child(div().text_color(t.dim).child("esc/h 返回 · o 在 tab 中打开")))
        .child(div().flex_1().min_h(0).p(10)
          .child(d.error
            ? div().text_color(t.blocked ?? t.muted).child(d.error)
            : TextView.markdown(`workdoc-${d.name}`, d.md || (d.loading ? "" : "(empty)"))
                .scrollable(true).selectable(true)))
        .child(this.bar(t, "esc/h 返回 · o 在 tab 中打开 · 点击列表行切换"));
    }
    return v_flex().size_full().min_h(0).track_focus(this.h).on_key_down((e, cx) => this.onKey(e, cx))
      .child(h_flex().px(10).py(5).gap(8).items_center().border_b(1).border_color(t.border).text_size(11).text_color(t.muted)
        .child(div().font_semibold().child("Works"))
        .child(div().text_color(t.dim).child(status))
        .when(flagged.length > 0, (el) => el.child(div().text_color(t.blocked ?? t.dim).child(`待清理 ${flagged.length}`)))
        .child(div().flex_1())
        .when(Boolean(health), (el) => el.child(div().text_color(t.dim).child(health))))
      .child(div().px(10).py(4).border_b(1).border_color(t.border)
        .child(div().h(24).px(8).flex().items_center().rounded(6).border_1().border_color(t.border)
          .cursor_text()
          .child(Input.new(this.input).h_full().text_size(11.5))))
      .child(v_flex().flex_1().min_h(0)
        .child(v_flex().flex_1().min_h(0).py(4).overflow_y_scrollbar()
          .when(flagged.length > 0, (el) => el.child(div().px(8).py(2).text_size(10).text_color(t.blocked ?? t.dim).child(`待清理 · ${flagged.length}`)))
          .children(flagged.map((e) => this.row(e.w, e.i, t, e.flag)))
          .when(flagged.length > 0 && rest.length > 0, (el) => el.child(div().px(8).py(2).text_size(10).text_color(t.dim).child(`其他 · ${rest.length}`)))
          .children(rest.map((e) => this.row(e.w, e.i, t, null))))
        .child(div().h(1).flex_none().bg(t.border))
        .child(v_flex().h(400).flex_none().min_h(0).overflow_y_scrollbar().children([this.detail(t)])))
      .child(this.bar(t, "j/k 移动 · enter SESSION(md) · 点成员/目录开文件树 · o tab · f 终端 · / 过滤 · d 磁盘 · r 刷新"));
  }
}
