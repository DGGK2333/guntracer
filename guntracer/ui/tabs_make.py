# -*- coding: utf-8 -*-
"""制作宏页：选图 → 检测 → 调参 → 生成（可一键装进 QuickInput）。"""

import json
import os
import re
import tkinter as tk
from tkinter import filedialog, messagebox
from typing import List, Optional, Tuple

import ttkbootstrap as ttk

from .. import quickinput
from ..core import store
from ..core import detect as D
from ..core import macro as M
from ..core import pipeline
from ..core.gain import Gain, presets as gain_presets
from . import common, theme
from .widgets import Card, Collapsible, ImageCanvas, ScrolledFrame

IMAGE_TYPES = [("图片", "*.png *.jpg *.jpeg *.bmp *.webp"), ("所有文件", "*.*")]
MODE_LABELS = {"auto": "绿点（自动回退黑孔）", "green": "绿点标记", "blackhat": "黑孔靶纸"}
MODE_KEYS = {v: k for k, v in MODE_LABELS.items()}
GAIN_PRESETS = gain_presets()


class MakeTab(ttk.Frame):
    def __init__(self, master, app):
        super().__init__(master, padding=(8, 8))
        self.app = app
        self.samples: List[str] = []
        self.detection = None
        self._user_points: Optional[List[Tuple[float, float]]] = None
        self._name_touched = False
        # 倍率相关变量在底栏构建前就要存在（参数卡的 trace 会引用）
        self.var_gain_y = tk.StringVar(value="1.0")
        self.var_gain_x = tk.StringVar(value="1.0")
        self.var_lock = tk.BooleanVar(value=False)
        self.var_ratio = tk.StringVar(value="")

        self.columnconfigure(1, weight=1)
        self.rowconfigure(0, weight=1)
        left = ScrolledFrame(self, width=400)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        right = ttk.Frame(self)
        right.grid(row=0, column=1, sticky="nsew")
        right.columnconfigure(0, weight=1)
        right.rowconfigure(1, weight=1)

        self._build_left(left.body)
        self._build_right(right)
        self._build_actions()
        self._load_defaults()

    # ------------------------------------------------------------ 左栏
    def _build_left(self, body) -> None:
        card = Card(body, "1 · 着弹图")
        card.pack(fill="x", pady=(0, 8))
        self.var_image = tk.StringVar(value="未选择")
        picker = ttk.Frame(card)
        picker.columnconfigure(0, weight=1)
        ttk.Entry(picker, textvariable=self.var_image, state="readonly").grid(
            row=0, column=0, sticky="ew", padx=(0, 6))
        ttk.Button(picker, text="选择…", width=7, bootstyle="secondary-outline",
                   command=self._choose_image).grid(row=0, column=1)
        card.add_full(picker)
        ttk.Label(card, text="样本（多张按发数平均，压抖动）",
                  style="Muted.TLabel").grid(row=card._row, column=0, columnspan=2,
                                             sticky="w", pady=(6, 2))
        card._row += 1
        self.sample_list = tk.Listbox(card, height=2, activestyle="none", bd=0,
                                      highlightthickness=0, font=(theme.UI_FONT, 9))
        card.add_full(self.sample_list, pady=(0, 4))
        card.add_full(common.action_row(card, [
            ("追加样本", "secondary-outline", self._add_sample),
            ("移除所选", "secondary-outline", self._remove_sample),
            ("清空", "secondary-outline", self._clear_samples),
        ]))

        card = Card(body, "2 · 检测")
        card.pack(fill="x", pady=(0, 8))
        self.var_mode = tk.StringVar(value=MODE_LABELS["auto"])
        self.var_expected = tk.StringVar(value="0")
        self.var_prune = tk.BooleanVar(value=True)
        common.build_form(card, [
            common.Field("模式", self.var_mode, "combo", values=list(MODE_LABELS.values())),
            common.Field("目标发数", self.var_expected, width=8,
                         hint="0 = 自动；填了就按此数收敛"),
            common.Field("", self.var_prune, "check", hint="剔除贴得过近的疑似假点"),
        ])
        card.add_full(common.action_row(card, [
            ("重新检测", "secondary", self._run_detect),
            ("按图名猜射速", "secondary-outline", self._auto_params),
        ]))
        self._detect_info = common.InfoLabel(card, "尚未检测", wrap=340)
        card.add_full(self._detect_info)

        card = Card(body, "3 · 参数")
        card.pack(fill="x", pady=(0, 8))
        self.var_rpm = tk.StringVar(value="700")
        self.var_name = tk.StringVar(value="")
        self.var_segments = tk.StringVar(value="自动")
        self.var_sx = tk.StringVar(value="1.7")
        self.var_sy = tk.StringVar(value="0.7")
        self.var_min_wait = tk.StringVar(value="8.0")
        self.var_cap = tk.StringVar(value="8")
        common.build_form(card, [
            common.Field("射速", self.var_rpm, hint="每分发射速，填错最致命"),
            common.Field("宏名", self.var_name, width=24, on_change=self._mark_name_touched),
            common.Field("段数", self.var_segments, "combo",
                         values=["自动"] + [str(i) for i in range(2, 9)],
                         hint="射速越快段数越少"),
        ])

        advanced = Collapsible(card, "高级：基准缩放 / 最小等待 / 段数上限")
        card.add_full(advanced)
        body = advanced.body
        body.columnconfigure(0, weight=1)
        body.columnconfigure(1, weight=1)

        def pair(left: common.Field, right: common.Field) -> None:
            row = ttk.Frame(body)
            row.pack(fill="x", pady=2)
            ttk.Label(row, text=left.label, width=7, anchor="w").pack(side="left")
            left.widget(row).pack(side="left", padx=(0, 10))
            ttk.Label(row, text=right.label, width=7, anchor="w").pack(side="left")
            right.widget(row).pack(side="left")

        pair(common.Field("基准X", self.var_sx, width=7),
             common.Field("基准Y", self.var_sy, width=7))
        pair(common.Field("最小等待", self.var_min_wait, width=7),
             common.Field("段数上限", self.var_cap, width=7))
        ttk.Label(body, text="基准 = 计数/像素；改了需重新生成",
                  style="Muted.TLabel", wraplength=340, justify="left").pack(anchor="w")

        card = Card(body, "4 · 预估")
        card.pack(fill="x")
        self.var_preview = tk.StringVar(value="选图并检测后显示时间轴预估")
        ttk.Label(card, textvariable=self.var_preview, style="Mono.TLabel",
                  wraplength=340, justify="left").grid(
            row=card._row, column=0, columnspan=2, sticky="w", pady=(0, 4))
        card._row += 1
        card.add_full(common.action_row(card, [
            ("批量：按 JSON 清单整目录生成", "secondary-outline", self._batch_import),
        ]))

        for var in (self.var_rpm, self.var_sx, self.var_sy, self.var_min_wait,
                    self.var_cap, self.var_expected, self.var_name, self.var_segments):
            var.trace_add("write", lambda *_: self._update_preview())
        self.var_rpm.trace_add("write", lambda *_: self._auto_name())
        for var in (self.var_gain_y, self.var_gain_x, self.var_ratio,
                    self.var_sx, self.var_sy):
            var.trace_add("write", lambda *_: self._update_gain_info())

    def _build_actions(self) -> None:
        """常驻底栏：倍率与生成按钮，任何窗口高度都在屏幕内。"""
        bar = ttk.Frame(self, padding=(0, 6, 0, 0))
        bar.grid(row=1, column=0, columnspan=2, sticky="ew")
        bar.columnconfigure(5, weight=1)
        bar.columnconfigure(8, weight=1)

        ttk.Label(bar, text="Y 倍率").grid(row=0, column=0, sticky="w")
        ttk.Entry(bar, textvariable=self.var_gain_y, width=6).grid(row=0, column=1, padx=(4, 10))
        ttk.Checkbutton(bar, text="比例锁定", variable=self.var_lock, bootstyle="round-toggle",
                        command=self._on_lock_toggle).grid(row=0, column=2, sticky="w")
        ttk.Label(bar, text="X = Y ×").grid(row=0, column=3, padx=(8, 2))
        self._ratio_entry = ttk.Entry(bar, textvariable=self.var_ratio, width=7)
        self._ratio_entry.grid(row=0, column=4)
        ttk.Label(bar, text="X 倍率").grid(row=0, column=6, sticky="w", padx=(10, 0))
        self._x_gain_entry = ttk.Entry(bar, textvariable=self.var_gain_x, width=6)
        self._x_gain_entry.grid(row=0, column=7, padx=(4, 0))
        self._x_gain_widgets = [self._x_gain_entry]
        for index, (text, gain) in enumerate(GAIN_PRESETS):
            ttk.Button(bar, text=text, width=4, bootstyle="link",
                       command=lambda g=gain: self._apply_gain_preset(g)).grid(
                row=0, column=9 + index, padx=(2, 0))
        bar.columnconfigure(9 + len(GAIN_PRESETS), weight=0)

        self._gain_info = common.InfoLabel(bar, "", wrap=520)
        self._gain_info.grid(row=1, column=0, columnspan=14, sticky="w", pady=(2, 2))

        ttk.Button(bar, text="生成并上机", bootstyle="success",
                   command=lambda: self._generate(True)).grid(
            row=2, column=0, columnspan=5, sticky="ew", padx=(0, 6))
        ttk.Button(bar, text="生成并保存", bootstyle="secondary",
                   command=lambda: self._generate(False)).grid(
            row=2, column=5, columnspan=5, sticky="ew", padx=(0, 6))
        ttk.Button(bar, text="装进 QuickInput（可选）", bootstyle="secondary-outline",
                   command=self._install_external).grid(
            row=2, column=10, columnspan=5, sticky="ew")
        ttk.Label(bar, text="「上机」= 立刻交给内置引擎，不需要任何第三方软件",
                  style="Muted.TLabel").grid(row=3, column=0, columnspan=15, sticky="w")

    # ------------------------------------------------------------ 右栏
    def _build_right(self, parent) -> None:
        bar = ttk.Frame(parent)
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        self.var_hint = tk.StringVar(value="")
        ttk.Label(bar, textvariable=self.var_hint, style="Muted.TLabel").pack(side="left")
        ttk.Button(bar, text="100%", width=6, bootstyle="secondary-outline",
                   command=lambda: self.canvas.reset_zoom()).pack(side="right", padx=(4, 0))
        ttk.Button(bar, text="适应窗口", width=8, bootstyle="secondary-outline",
                   command=lambda: self.canvas.fit()).pack(side="right")

        self.canvas = ImageCanvas(parent, on_change=self._on_points_changed,
                                  on_hint=self.var_hint.set)
        self.canvas.grid(row=1, column=0, sticky="nsew")

        tip = ttk.Frame(parent)
        tip.grid(row=2, column=0, sticky="ew", pady=(4, 0))
        ttk.Label(tip, text="左键空白加点 · 拖动已有点微调 · 右键删点 · 滚轮缩放 · 中键平移",
                  style="Muted.TLabel").pack(side="left")
        ttk.Button(tip, text="清空手动点", bootstyle="secondary-outline",
                   command=self._clear_manual).pack(side="right")

        self.warn_text = common.WarnPanel(parent, height=4)
        self.warn_text.grid(row=3, column=0, sticky="ew", pady=(6, 0))

    # ------------------------------------------------------------ 初始化
    def _load_defaults(self) -> None:
        cfg = self.app.cfg
        self.var_sx.set(f"{cfg.scale_x:g}")
        self.var_sy.set(f"{cfg.scale_y:g}")
        self.var_min_wait.set(f"{cfg.min_wait:g}")
        self.var_cap.set(str(cfg.max_segments))
        self.var_rpm.set(f"{cfg.default_rpm:g}")
        self.var_expected.set(str(cfg.expected_dots or 0))
        self.var_mode.set(MODE_LABELS.get(cfg.detection_mode, MODE_LABELS["auto"]))
        self.var_gain_y.set(f"{cfg.gain_y:g}")
        self.var_gain_x.set(f"{cfg.gain_x:g}")
        self.var_lock.set(bool(cfg.gain_lock))
        if cfg.gain_ratio:
            self.var_ratio.set(f"{cfg.gain_ratio:g}")
        self._sync_gain_locked()
        self._refresh_sample_list()

    def refresh(self) -> None:
        pass

    def _mode_key(self) -> str:
        return MODE_KEYS.get(self.var_mode.get(), "auto")

    def _refresh_sample_list(self) -> None:
        self.sample_list.delete(0, "end")
        for path in self.samples:
            self.sample_list.insert("end", os.path.basename(path))
        self.var_image.set(self.samples[0] if self.samples else "未选择")

    # ------------------------------------------------------------ 选图
    def _choose_image(self) -> None:
        start = os.path.dirname(self.samples[0]) if self.samples else os.path.expanduser("~")
        path = filedialog.askopenfilename(title="选择着弹图", initialdir=start,
                                          filetypes=IMAGE_TYPES)
        if not path:
            return
        self.samples = [path]
        self.app.cfg.remember_image(path)
        self.app.cfg.save()
        self._refresh_sample_list()
        self._name_touched = False
        self._auto_name(force=True)
        self._run_detect()

    def _add_sample(self) -> None:
        start = os.path.dirname(self.samples[0]) if self.samples else ""
        path = filedialog.askopenfilename(title="追加样本", initialdir=start,
                                          filetypes=IMAGE_TYPES)
        if not path or path in self.samples:
            return
        self.samples.append(path)
        self.app.cfg.remember_image(path)
        self.app.cfg.save()
        self._refresh_sample_list()
        self._run_detect()

    def _remove_sample(self) -> None:
        selection = self.sample_list.curselection()
        if not selection:
            return
        del self.samples[selection[0]]
        self._refresh_sample_list()
        if self.samples:
            self._run_detect()
        else:
            self.canvas.set_image(None)
            self._detect_info.set("尚未检测")

    def _clear_samples(self) -> None:
        self.samples = []
        self._user_points = None
        self._refresh_sample_list()
        self.canvas.set_image(None)
        self._detect_info.set("尚未检测")
        self.var_preview.set("选图并检测后显示时间轴预估")

    # ------------------------------------------------------------ 检测
    def _detect_kwargs(self) -> dict:
        return dict(mode=self._mode_key(),
                    expected=common.int_num(self.var_expected, 0),
                    prune=bool(self.var_prune.get()))

    def _run_detect(self) -> None:
        if not self.samples:
            return
        self._user_points = None
        try:
            image = D.imread_unicode(self.samples[0])
            if image is None:
                raise RuntimeError("图片读取失败")
            kw = self._detect_kwargs()
            results = [D.detect(image, **kw)]
            for path in self.samples[1:]:
                other = D.imread_unicode(path)
                if other is None:
                    raise RuntimeError(f"图片读取失败: {os.path.basename(path)}")
                results.append(D.detect(other, **kw))

            if len(results) == 1:
                self.detection = results[0]
                dots, warnings = results[0].dots, results[0].warnings
            else:
                dots, extra = D.average_detections(results)
                warnings = results[0].warnings + extra
                self.detection = D.Detection(dots=dots, mode=results[0].mode,
                                             warnings=warnings, width=results[0].width,
                                             height=results[0].height)

            self.canvas.set_image(image, fit=self.canvas._image is None)
            self.canvas.set_points([(d.x, d.y, d.r) for d in dots])
            label = {"green": "绿点", "blackhat": "黑孔"}.get(self.detection.mode, "绿点")
            self._detect_info.set(
                f"{label}模式 · 检出 {len(dots)} 个 → 补偿 {max(0, len(dots) - 1)} 段"
                f"{' · 多样本平均' if len(self.samples) > 1 else ''}")
            self.warn_text.show(warnings)
            self._auto_name()
            self.app.log(f"检测 {os.path.basename(self.samples[0])}: {len(dots)} 个点")
        except Exception as exc:  # noqa: BLE001
            self.detection = None
            self._detect_info.set(f"检测失败：{exc}")
            self.warn_text.show([str(exc)], level="err")
            self.app.log(f"检测失败: {exc}", "error")
        self._update_preview()

    def _auto_name(self, force: bool = False) -> None:
        if not self.samples:
            return
        if not force and self._name_touched and self.var_name.get().strip():
            return  # 用户手写的名字不被自动命名冲掉
        stem = os.path.splitext(os.path.basename(self.samples[0]))[0].replace(" ", "_")
        self.var_name.set(f"{stem}_{common.num(self.var_rpm, 700):g}")

    # ---- 倍率 ----
    def _gain(self) -> Gain:
        ratio = common.num(self.var_ratio, 0) or None
        return Gain(y_factor=common.num(self.var_gain_y, 1.0),
                    x_factor=common.num(self.var_gain_x, 1.0),
                    lock=bool(self.var_lock.get()), ratio=ratio)

    def _on_lock_toggle(self) -> None:
        if self.var_lock.get() and not self.var_ratio.get().strip():
            # 首次锁定：用当前基准比填上，等价于等比放大
            try:
                base = common.num(self.var_sx, 1.7) / common.num(self.var_sy, 0.7)
            except ZeroDivisionError:
                base = 1.0
            self.var_ratio.set(f"{base:.4g}")
        self._sync_gain_locked()

    def _sync_gain_locked(self) -> None:
        """锁定时 X 倍率由 Y 推出，输入框置灰；显示实际缩放。"""
        locked = bool(self.var_lock.get())
        for widget in self._x_gain_widgets:
            try:
                widget.configure(state="disabled" if locked else "normal")
            except tk.TclError:
                pass
        self._ratio_entry.configure(state="normal" if locked else "disabled")
        self._update_gain_info()

    def _apply_gain_preset(self, gain: Gain) -> None:
        self.var_lock.set(True)
        self.var_gain_y.set(f"{gain.y_factor:g}")
        if not self.var_ratio.get().strip():
            self._on_lock_toggle()
        self._sync_gain_locked()

    def _update_gain_info(self) -> None:
        try:
            gain = self._gain()
            base_x, base_y = common.num(self.var_sx, 1.7), common.num(self.var_sy, 0.7)
            gain.validate(base_x, base_y)
            if gain.lock:
                self.var_gain_x.set(f"{gain.shown_x_factor(base_x, base_y):.4g}")
            self._gain_info.set(gain.summary(base_x, base_y))
        except (ValueError, ZeroDivisionError) as exc:
            self._gain_info.set(f"倍率不合法：{exc}")

    def _mark_name_touched(self) -> None:
        self._name_touched = True

    def _auto_params(self) -> None:
        """按图名里的数字猜射速，猜不到就保留当前值。"""
        if not self.samples:
            return
        stem = os.path.splitext(os.path.basename(self.samples[0]))[0]
        candidates = [int(n) for n in re.findall(r"(\d{2,4})", stem) if 100 <= int(n) <= 2000]
        if candidates:
            self.var_rpm.set(str(candidates[-1]))
            self.app.log(f"按图名猜射速 {candidates[-1]}")
        else:
            self.app.log("图名里没有像射速的数字，保持当前值", "warn")
        self._auto_name()

    # ------------------------------------------------------------ 手动点
    def _on_points_changed(self, points) -> None:
        if not points:
            self._user_points = None
            self._detect_info.set("没有点")
            self._update_preview()
            return
        self._user_points = list(points)
        self._detect_info.set(f"人工修正 · {len(points)} 个 → 补偿 {len(points) - 1} 段")
        size = self.canvas._image.size if self.canvas._image else (0, 0)
        self.warn_text.show(D.check_dots([D.Dot(x=p[0], y=p[1]) for p in points],
                                         size[0], size[1]))
        self._update_preview()

    def _clear_manual(self) -> None:
        self._user_points = None
        self._run_detect()

    # ------------------------------------------------------------ 预估
    def _current_points(self):
        if self._user_points is not None:
            return [(p[0], p[1]) for p in self._user_points]
        if self.detection is not None:
            return [(d.x, d.y) for d in self.detection.dots]
        return []

    def _update_preview(self) -> None:
        points = self._current_points()
        if len(points) < 2:
            self.var_preview.set("选图并检测后显示时间轴预估")
            return
        rpm = common.num(self.var_rpm, 0)
        if rpm <= 0:
            self.var_preview.set("射速必须大于 0")
            return
        min_wait = common.num(self.var_min_wait, M.DEFAULT_MIN_WAIT)
        cap = common.int_num(self.var_cap, M.DEFAULT_MAX_SEGMENTS)
        seg_text = self.var_segments.get()
        seg = None if seg_text == "自动" else int(seg_text)

        interval = 60000.0 / rpm
        auto = M.choose_segments(rpm, min_wait, cap)
        use = auto if seg is None else max(2, min(seg, cap))
        n_wait = use + 1
        wait_total = max(int(round(interval)), n_wait)
        speed = wait_total / interval
        per_wait = wait_total / n_wait / speed

        dots = [type("D", (), {"x": p[0], "y": p[1]}) for p in points]
        cx, cy, _ = pipeline.compute_offsets(
            dots, common.num(self.var_sx, 1.7), common.num(self.var_sy, 0.7))
        self.var_preview.set(
            f"每发 {interval:.3f} ms · {'自动' if seg is None else '手动'} {use} 段"
            f"（自动档 {auto}）\n"
            f"每段等待 ≈ {per_wait:.1f} ms · speed {speed:.6f} · "
            f"实测 {60000.0 / (wait_total / speed):.3f} 发/分\n"
            f"{len(points)} 点 → {len(points) - 1} 段 · 总位移 x={sum(cx)} y={sum(cy)} 计数")

    # ------------------------------------------------------------ 生成
    def _build_options(self) -> pipeline.Options:
        seg_text = self.var_segments.get()
        return pipeline.Options(
            rpm=common.num(self.var_rpm, 700),
            name=self.var_name.get().strip(),
            scale_x=common.num(self.var_sx, 1.7),
            scale_y=common.num(self.var_sy, 0.7),
            segments=None if seg_text == "自动" else int(seg_text),
            min_wait=common.num(self.var_min_wait, M.DEFAULT_MIN_WAIT),
            cap=common.int_num(self.var_cap, M.DEFAULT_MAX_SEGMENTS),
            detection_mode=self._mode_key(),
            expected=common.int_num(self.var_expected, 0),
            prune=bool(self.var_prune.get()),
            trigger_vk=self.app.cfg.engine_trigger_vk,
            gain=self._gain(),
        )

    def _install_external(self) -> None:
        """生成后装进 QuickInput——**可选**，没装就只保存在工程目录。"""
        self._generate(False, install_external=True)

    def _generate(self, activate: bool, install_external: bool = False) -> None:
        if not self.samples:
            messagebox.showinfo("还没选图", "先选一张着弹图。")
            return
        opts = self._build_options()
        opts.name = store.sanitize_name(opts.name or "macro")
        self.app.cfg.gain_y = opts.gain.y_factor
        self.app.cfg.gain_x = opts.gain.x_factor
        self.app.cfg.gain_lock = opts.gain.lock
        self.app.cfg.gain_ratio = opts.gain.ratio or 0.0
        self.app.cfg.save()
        ofk = self._user_points      # 画布上报的人工修正点；None 表示走检测
        self.configure(cursor="watch")
        try:
            gen = pipeline.generate(self.samples, opts, override_dots=ofk)
            out_dir = self.app.cfg.resolved_out_dir()
            written = pipeline.write_outputs(gen, out_dir)
            self.app.library.set_out_dir(out_dir)
            self.app.library.record_generation(gen)
            self.app.log(f"生成 {gen.name}: {len(gen.build.rows)} 段 · "
                         f"实测 {gen.build.real_rpm:.3f} 发/分 · {written['json']}", "ok")

            if install_external:
                root = self.app.qi_root
                if not root:
                    self.app.log("没找到 QuickInput（本工具不需要它，宏已保存在工程目录）", "warn")
                else:
                    result = quickinput.install(gen.macro, gen.name, root,
                                                backup=self.app.cfg.install_backup)
                    self.app.log(f"已装进 QuickInput：{result['path']}", "ok")
                    if quickinput.is_running():
                        self.app.log("QuickInput 正在运行：它只在启动时扫目录，需重开才能看到这个宏", "warn")

            self.app.refresh_after_change()
            if activate:
                self.app.activate_macro(gen.name)
            else:
                self.app.tab_engine.select_macro(gen.name)
            self.var_preview.set(
                f"已生成 {gen.name}\n"
                f"{len(gen.build.rows)} 段 × {gen.build.segments} 分 · "
                f"{gen.build.real_rpm:.3f} 发/分\n"
                f"总位移 x={gen.build.total_x} y={gen.build.total_y} 计数")
        except Exception as exc:  # noqa: BLE001
            self.app.log(f"生成失败: {exc}", "error")
            messagebox.showerror("生成失败", str(exc))
        finally:
            self.configure(cursor="")

    # ------------------------------------------------------------ 批量
    def _batch_import(self) -> None:
        path = filedialog.askopenfilename(title="选择批量清单 JSON",
                                          filetypes=[("JSON 清单", "*.json")])
        if path:
            self._batch_run(path)

    def _batch_run(self, path: str) -> None:
        """清单落在磁盘上的实现（界面可测）。

        逐条独立：一把失败不影响其它。清单里的相对路径按清单文件所在目录解析。
        """
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError) as exc:
            messagebox.showerror("清单读取失败", str(exc))
            return
        entries = data.get("guns", data) if isinstance(data, dict) else {}
        if not isinstance(entries, dict) or not entries:
            self.app.log('清单里没有条目（需要 {"图名.png": {"rpm": 600}} 形式）', "error")
            return

        base_dir = os.path.dirname(os.path.abspath(path))
        out_dir = self.app.cfg.resolved_out_dir()
        jobs, failed = [], []
        for filename, item in entries.items():
            if str(filename).startswith("_"):
                continue
            rpm = item.get("rpm") if isinstance(item, dict) else item
            custom = item.get("name") if isinstance(item, dict) else None
            image = os.path.join(base_dir, filename)
            if not rpm:
                failed.append((filename, "rpm 未填"))
                continue
            if not os.path.isfile(image):
                failed.append((filename, "图片不存在"))
                continue
            opts = self._build_options()
            opts.rpm = float(rpm)
            stem = os.path.splitext(os.path.basename(image))[0].replace(" ", "_")
            opts.name = store.sanitize_name(custom or f"{stem}_{float(rpm):g}")
            jobs.append(([image], opts))

        if not jobs:
            self.app.log(f"批量无可处理条目：失败 {len(failed)}", "warn")
            for filename, why in failed:
                self.app.log(f"  跳过 {filename}: {why}", "warn")
            return

        self.app.log(f"批量开始：{len(jobs)} 条待生成（多线程并行）· 清单 {os.path.basename(path)}")
        self.configure(cursor="watch")
        try:
            results = pipeline.generate_batch(jobs, out_dir)
        finally:
            self.configure(cursor="")

        done = 0
        for result in results:
            if result.get("ok"):
                done += 1
                self.app.log(f"  ✓ {result['image']} → {result['name']} · "
                             f"{result['rpm']:.1f} 发/分", "ok")
                for warn in result.get("warnings", [])[:3]:
                    self.app.log(f"    ! {warn}", "warn")
                # 并发路径拿不回 Generation 对象，按名字补登记元数据
                self.app.library.update_meta(
                    result["name"], rpm=result["rpm"], image=result["image"],
                    blocks=result["blocks"], segments=result["segments"])
            else:
                failed.append((result.get("name", "?"), result.get("error", "未知错误")))
                self.app.log(f"  ✗ {result.get('name')}: {result.get('error')}", "error")

        self.app.log(f"批量结束：成功 {done}，失败 {len(failed)}", "ok" if done else "warn")
        for filename, why in failed:
            self.app.log(f"  跳过 {filename}: {why}", "warn")
        self.app.refresh_after_change()
