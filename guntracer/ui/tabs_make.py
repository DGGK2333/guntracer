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
from ..core import macro as M
from ..core import pipeline
from . import theme
from .widgets import Card, ImageCanvas, ScrolledFrame

IMAGE_TYPES = [("图片", "*.png *.jpg *.jpeg *.bmp *.webp"), ("所有文件", "*.*")]


def _num(var, default: float) -> float:
    try:
        text = str(var.get()).strip().replace(",", ".")
        return float(text) if text else default
    except (TypeError, ValueError):
        return default


class MakeTab(ttk.Frame):
    def __init__(self, master, app):
        super().__init__(master, padding=(8, 8))
        self.app = app
        self.samples: List[str] = []
        self.detection = None
        self._user_points: Optional[List[Tuple[float, float]]] = None
        self._last_gen = None
        self._name_touched = False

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
        self._load_defaults()

    # ------------------------------------------------------------ 左栏
    def _build_left(self, body) -> None:
        # --- 1 着弹图
        card_img = Card(body, "1 · 着弹图")
        card_img.pack(fill="x", pady=(0, 8))

        picker = ttk.Frame(card_img)
        picker.columnconfigure(0, weight=1)
        self.var_image = tk.StringVar(value="未选择")
        ttk.Entry(picker, textvariable=self.var_image, state="readonly").grid(
            row=0, column=0, sticky="ew", padx=(0, 6))
        ttk.Button(picker, text="选择…", width=7, bootstyle="secondary-outline",
                   command=self._choose_image).grid(row=0, column=1)
        card_img.add_full(picker)

        ttk.Label(card_img, text="样本（多张同枪图按发次数值平均，压抖动）",
                  style="Muted.TLabel").grid(row=card_img._row, column=0, columnspan=2,
                                             sticky="w", pady=(6, 2))
        card_img._row += 1
        self.sample_list = tk.Listbox(card_img, height=3, activestyle="none",
                                      bd=0, highlightthickness=0,
                                      font=(theme.UI_FONT, 9))
        card_img.add_full(self.sample_list, pady=(0, 4))

        sample_btns = ttk.Frame(card_img)
        ttk.Button(sample_btns, text="追加样本", bootstyle="secondary-outline",
                   command=self._add_sample).pack(side="left", padx=(0, 4))
        ttk.Button(sample_btns, text="移除所选", bootstyle="secondary-outline",
                   command=self._remove_sample).pack(side="left", padx=(0, 4))
        ttk.Button(sample_btns, text="清空", bootstyle="secondary-outline",
                   command=self._clear_samples).pack(side="left")
        card_img.add_full(sample_btns)

        # --- 2 检测
        card_det = Card(body, "2 · 检测")
        card_det.pack(fill="x", pady=(0, 8))

        self.var_mode = tk.StringVar(value="绿点（自动回退黑孔）")
        mode_box = ttk.Combobox(card_det, textvariable=self.var_mode, state="readonly",
                                values=["绿点（自动回退黑孔）", "绿点标记", "黑孔靶纸"])
        card_det.add("模式", mode_box)

        self.var_expected = tk.StringVar(value="0")
        card_det.add("目标发数", ttk.Entry(card_det, textvariable=self.var_expected, width=8),
                     hint="0 = 自动。填了就按这个数收敛（多余的点按“最像假点”剔除）")

        self.var_prune = tk.BooleanVar(value=True)
        card_det.add_full(ttk.Checkbutton(card_det, text="剔除贴得过近的疑似假点",
                                          variable=self.var_prune, bootstyle="round-toggle"))

        detect_btns = ttk.Frame(card_det)
        ttk.Button(detect_btns, text="重新检测", bootstyle="secondary",
                   command=self._run_detect).pack(side="left", padx=(0, 6))
        ttk.Button(detect_btns, text="按图名猜射速", bootstyle="secondary-outline",
                   command=self._auto_params).pack(side="left")
        card_det.add_full(detect_btns)

        self.var_detect_info = tk.StringVar(value="尚未检测")
        ttk.Label(card_det, textvariable=self.var_detect_info, style="Muted.TLabel",
                  wraplength=340, justify="left").grid(
            row=card_det._row, column=0, columnspan=2, sticky="w", pady=(6, 0))
        card_det._row += 1

        # --- 3 参数
        card_par = Card(body, "3 · 参数")
        card_par.pack(fill="x", pady=(0, 8))

        self.var_rpm = tk.StringVar(value="700")
        card_par.add("射速", ttk.Entry(card_par, textvariable=self.var_rpm, width=10),
                     hint="每分发射速（循环色带同色即可）。填错比任何参数都致命")

        self.var_name = tk.StringVar(value="")
        name_entry = ttk.Entry(card_par, textvariable=self.var_name)
        name_entry.bind("<KeyRelease>", lambda _e: self._mark_name_touched())
        card_par.add("宏名", name_entry)

        self.var_segments = tk.StringVar(value="自动")
        card_par.add("段数", ttk.Combobox(card_par, textvariable=self.var_segments,
                                          state="readonly",
                                          values=["自动"] + [str(i) for i in range(2, 9)]),
                     hint="每发拆成几次位移。射速越快段数越少，自动档按表 + 最小等待钳制")

        self.var_sx = tk.StringVar(value="1.7")
        self.var_sy = tk.StringVar(value="0.7")
        card_par.add_row_pair("缩放X", ttk.Entry(card_par, textvariable=self.var_sx, width=8),
                              "缩放Y", ttk.Entry(card_par, textvariable=self.var_sy, width=8))
        ttk.Label(card_par, text="鼠标计数 / 像素。压不住就调大 Y，压过头调小 Y，横飘微调 X",
                  style="Muted.TLabel", wraplength=340, justify="left").grid(
            row=card_par._row, column=0, columnspan=2, sticky="w", pady=(0, 4))
        card_par._row += 1

        self.var_min_wait = tk.StringVar(value="8.0")
        self.var_cap = tk.StringVar(value="8")
        card_par.add_row_pair("最小等待", ttk.Entry(card_par, textvariable=self.var_min_wait, width=8),
                              "段数上限", ttk.Entry(card_par, textvariable=self.var_cap, width=8))

        # --- 4 生成
        card_out = Card(body, "4 · 生成")
        card_out.pack(fill="x")

        self.var_preview = tk.StringVar(value="选图并检测后显示时间轴预估")
        ttk.Label(card_out, textvariable=self.var_preview, style="Mono.TLabel",
                  wraplength=340, justify="left").grid(
            row=card_out._row, column=0, columnspan=2, sticky="w", pady=(0, 8))
        card_out._row += 1

        btns = ttk.Frame(card_out)
        ttk.Button(btns, text="生成并保存", bootstyle="success",
                   command=lambda: self._generate(False)).pack(side="left", padx=(0, 6), fill="x", expand=True)
        ttk.Button(btns, text="生成并安装", bootstyle="info",
                   command=lambda: self._generate(True)).pack(side="left", fill="x", expand=True)
        card_out.add_full(btns)

        batch_row = ttk.Frame(card_out)
        ttk.Button(batch_row, text="批量：按 JSON 清单整目录生成", bootstyle="secondary-outline",
                   command=self._batch_import).pack(fill="x")
        card_out.add_full(batch_row)

        for var in (self.var_rpm, self.var_sx, self.var_sy, self.var_min_wait,
                    self.var_cap, self.var_expected, self.var_name):
            var.trace_add("write", lambda *_: self._update_preview())
        self.var_segments.trace_add("write", lambda *_: self._update_preview())
        # 改射速时同步宏名尾巴（用户手改过名字就不动）
        self.var_rpm.trace_add("write", lambda *_: self._auto_name())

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

        self.warn_text = tk.Text(parent, height=4, wrap="word", bd=0,
                                 font=(theme.UI_FONT, 9),
                                 background=self.app.style.colors.inputbg,
                                 foreground=self.app.style.colors.fg)
        self.warn_text.grid(row=3, column=0, sticky="ew", pady=(6, 0))
        self.warn_text.configure(state="disabled")

    # ------------------------------------------------------------ 初始化 / 刷新
    def _load_defaults(self) -> None:
        cfg = self.app.cfg
        self.var_sx.set(f"{cfg.scale_x:g}")
        self.var_sy.set(f"{cfg.scale_y:g}")
        self.var_min_wait.set(f"{cfg.min_wait:g}")
        self.var_cap.set(str(cfg.max_segments))
        self.var_rpm.set(f"{cfg.default_rpm:g}")
        self.var_expected.set(str(cfg.expected_dots or 0))
        mode_map = {"auto": "绿点（自动回退黑孔）", "green": "绿点标记", "blackhat": "黑孔靶纸"}
        self.var_mode.set(mode_map.get(cfg.detection_mode, "绿点（自动回退黑孔）"))
        self._refresh_sample_list()

    def refresh(self) -> None:
        pass

    def _mode_key(self) -> str:
        return {"绿点（自动回退黑孔）": "auto",
                "绿点标记": "green",
                "黑孔靶纸": "blackhat"}.get(self.var_mode.get(), "auto")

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
        path = filedialog.askopenfilename(title="追加样本（同一把枪的另一张着弹图）",
                                          initialdir=os.path.dirname(self.samples[0]) if self.samples else "",
                                          filetypes=IMAGE_TYPES)
        if not path:
            return
        if path in self.samples:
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
            self.var_detect_info.set("尚未检测")

    def _clear_samples(self) -> None:
        self.samples = []
        self._user_points = None
        self._refresh_sample_list()
        self.canvas.set_image(None)
        self.var_detect_info.set("尚未检测")
        self.var_preview.set("选图并检测后显示时间轴预估")

    # ------------------------------------------------------------ 检测
    def _run_detect(self) -> None:
        if not self.samples:
            return
        from ..core import detect as D

        self._user_points = None
        try:
            image = D.imread_unicode(self.samples[0])
            if image is None:
                raise RuntimeError("图片读取失败")
            if len(self.samples) == 1:
                result = D.detect(image, mode=self._mode_key(),
                                  expected=int(_num(self.var_expected, 0)),
                                  prune=bool(self.var_prune.get()))
                self.detection = result
                dots = result.dots
                warnings = result.warnings
            else:
                results = []
                for path in self.samples:
                    img = D.imread_unicode(path)
                    if img is None:
                        raise RuntimeError(f"图片读取失败: {os.path.basename(path)}")
                    results.append(D.detect(img, mode=self._mode_key(),
                                            expected=int(_num(self.var_expected, 0)),
                                            prune=bool(self.var_prune.get())))
                dots, extra = D.average_detections(results)
                warnings = results[0].warnings + extra
                self.detection = D.Detection(dots=dots, mode=results[0].mode,
                                             warnings=warnings, width=results[0].width,
                                             height=results[0].height)
            self.canvas.set_image(image, fit=self.canvas._image is None)
            self.canvas.set_points([(d.x, d.y, d.r) for d in dots])
            mode_label = {"green": "绿点", "blackhat": "黑孔", "auto": "绿点"}.get(self.detection.mode, self.detection.mode)
            self.var_detect_info.set(
                f"{mode_label}模式 · 检出 {len(dots)} 个 → 补偿 {max(0, len(dots) - 1)} 段"
                f"{' · 多样本平均' if len(self.samples) > 1 else ''}")
            self._show_warnings(warnings)
            self._auto_name()
            self.app.log(f"检测 {os.path.basename(self.samples[0])}: {len(dots)} 个点")
        except Exception as exc:  # noqa: BLE001
            self.detection = None
            self.var_detect_info.set(f"检测失败：{exc}")
            self._show_warnings([str(exc)], error=True)
            self.app.log(f"检测失败: {exc}", "error")
        self._update_preview()

    def _auto_name(self, force: bool = False) -> None:
        if not self.samples:
            return
        if not force and self._name_touched and self.var_name.get().strip():
            return  # 用户手写的名字不被自动命名冲掉
        stem = os.path.splitext(os.path.basename(self.samples[0]))[0].replace(" ", "_")
        rpm = _num(self.var_rpm, 700)
        self.var_name.set(f"{stem}_{rpm:g}")

    def _mark_name_touched(self) -> None:
        self._name_touched = True

    def _auto_params(self) -> None:
        """按图名里的数字猜射速，猜不到就保留当前值。"""
        if not self.samples:
            return
        stem = os.path.splitext(os.path.basename(self.samples[0]))[0]
        numbers = re.findall(r"(\d{2,4})", stem)
        candidates = [int(n) for n in numbers if 100 <= int(n) <= 2000]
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
            self.var_detect_info.set("没有点")
            self._update_preview()
            return
        self._user_points = list(points)
        self.var_detect_info.set(
            f"人工修正 · {len(points)} 个 → 补偿 {len(points) - 1} 段")
        from ..core import detect as D

        warns = D.check_dots([D.Dot(x=p[0], y=p[1]) for p in points],
                             self.canvas._image.size[0] if self.canvas._image else 0,
                             self.canvas._image.size[1] if self.canvas._image else 0)
        self._show_warnings(warns)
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
        rpm = _num(self.var_rpm, 0)
        if rpm <= 0:
            self.var_preview.set("射速必须大于 0")
            return
        min_wait = _num(self.var_min_wait, M.DEFAULT_MIN_WAIT)
        cap = int(_num(self.var_cap, M.DEFAULT_MAX_SEGMENTS))
        seg_text = self.var_segments.get()
        seg = None if seg_text == "自动" else int(seg_text)
        sx = _num(self.var_sx, 1.7)
        sy = _num(self.var_sy, 0.7)

        interval = 60000.0 / rpm
        auto = M.choose_segments(rpm, min_wait, cap)
        use = auto if seg is None else max(2, min(seg, cap))
        n_wait = use + 1
        wait_total = max(int(round(interval)), n_wait)
        speed = wait_total / interval
        per_wait = wait_total / n_wait / speed

        dots = [type("D", (), {"x": p[0], "y": p[1]}) for p in points]
        cx, cy, _ = pipeline.compute_offsets(dots, sx, sy)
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
            rpm=_num(self.var_rpm, 700),
            name=self.var_name.get().strip(),
            scale_x=_num(self.var_sx, 1.7),
            scale_y=_num(self.var_sy, 0.7),
            segments=None if seg_text == "自动" else int(seg_text),
            min_wait=_num(self.var_min_wait, M.DEFAULT_MIN_WAIT),
            cap=int(_num(self.var_cap, M.DEFAULT_MAX_SEGMENTS)),
            detection_mode=self._mode_key(),
            expected=int(_num(self.var_expected, 0)),
            prune=bool(self.var_prune.get()),
            trigger_vk=self.app.cfg.engine_trigger_vk,
        )

    def _generate(self, install: bool) -> None:
        if not self.samples:
            messagebox.showinfo("还没选图", "先选一张着弹图。")
            return
        opts = self._build_options()
        name = quickinput.sanitize_name(opts.name or "macro")
        opts.name = name
        ofk = self._user_points  # 画布上报的人工修正点；None 表示走检测
        self.configure(cursor="watch")
        try:
            gen = pipeline.generate(self.samples, opts, override_dots=ofk)
            out_dir = self.app.cfg.resolved_out_dir()
            written = pipeline.write_outputs(gen, out_dir)
            self._last_gen = gen
            self.app.library.set_out_dir(out_dir)
            self.app.library.record_generation(gen)
            self.app.log(f"生成 {gen.name}: {len(gen.build.rows)} 段 · "
                         f"实测 {gen.build.real_rpm:.3f} 发/分 · {written['json']}", "ok")

            if install:
                root = self.app.qi_root
                if not root:
                    self.app.log("没找到 QuickInput 目录，宏只保存在工程目录；去「设置」里指定", "warn")
                else:
                    result = quickinput.install(gen.macro, gen.name, root,
                                                backup=self.app.cfg.install_backup)
                    self.app.log(f"已安装到 {result['path']}", "ok")
                    if quickinput.is_running():
                        self.app.log("QuickInput 正在运行：它只在启动时扫目录，需重开才能看到这个宏", "warn")

            self.app.refresh_after_change()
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
        """按清单文件批量生成：{"guns": {"akm.png": {"rpm": 600}}} 或 {"akm.png": 600}。

        逐条 try/except：一把失败不该带走整批。清单里的相对路径按清单文件所在目录解析。
        """
        path = filedialog.askopenfilename(title="选择批量清单 JSON",
                                          filetypes=[("JSON 清单", "*.json")])
        if not path:
            return
        self._batch_run(path)

    def _batch_run(self, path: str) -> None:
        """清单落在磁盘上的实现（界面可测）。"""
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError) as exc:
            messagebox.showerror("清单读取失败", str(exc))
            return
        entries = data.get("guns", data) if isinstance(data, dict) else {}
        if not isinstance(entries, dict) or not entries:
            self.app.log("清单里没有条目（需要 {\"图名.png\": {\"rpm\": 600}} 形式）", "error")
            return

        base_dir = os.path.dirname(os.path.abspath(path))
        out_dir = self.app.cfg.resolved_out_dir()
        jobs = []
        failed = []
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
            opts.name = quickinput.sanitize_name(custom or f"{stem}_{float(rpm):g}")
            jobs.append(([image], opts))

        if not jobs:
            self.app.log(f"批量无可处理条目：失败 {len(failed)}", "warn")
            for filename, why in failed:
                self.app.log(f"  跳过 {filename}: {why}", "warn")
            return

        self.app.log(f"批量开始：{len(jobs)} 条待生成（多进程并行）· 清单 {os.path.basename(path)}")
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
            else:
                failed.append((result.get("name", "?"), result.get("error", "未知错误")))
                self.app.log(f"  ✗ {result.get('name')}: {result.get('error')}", "error")

        # 进程池里拿不回 Generation 对象，按名字补登记元数据，宏库才能显示射速与源图
        for result in results:
            if result.get("ok"):
                self.app.library.update_meta(
                    result["name"], rpm=result["rpm"], image=result["image"],
                    blocks=result["blocks"], segments=result["segments"])

        self.app.log(f"批量结束：成功 {done}，失败 {len(failed)}",
                     "ok" if done else "warn")
        for filename, why in failed:
            self.app.log(f"  跳过 {filename}: {why}", "warn")
        self.app.refresh_after_change()

    # ------------------------------------------------------------ 警告
    def _show_warnings(self, warnings, error: bool = False) -> None:
        self.warn_text.configure(state="normal")
        self.warn_text.delete("1.0", "end")
        if not warnings:
            self.warn_text.insert("end", "弹道看起来正常，没有检测警告。")
            self.warn_text.tag_configure("ok", foreground=theme.COLOR_OK)
            self.warn_text.tag_add("ok", "1.0", "end")
        else:
            self.warn_text.tag_configure("warn" if not error else "err",
                                         foreground=theme.COLOR_WARN if not error else theme.COLOR_ERR)
            for text in warnings:
                self.warn_text.insert("end", f"· {text}\n")
            self.warn_text.tag_add("warn" if not error else "err", "1.0", "end")
        self.warn_text.configure(state="disabled")
