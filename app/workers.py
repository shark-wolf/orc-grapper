import os
import random
import re
import time
from pathlib import Path

import oci
from PySide6.QtCore import QThread, Signal

from app.config import RESULT_FILE, AppConfig
from app.oci_service import OciService
from app.utils import (
    ensure_ssh_keypair,
    format_error,
    play_success_beep,
    send_webhook,
    set_prevent_sleep,
)


class PreflightWorker(QThread):
    log_signal = Signal(str, str)
    done_signal = Signal(bool, str, str)

    def __init__(self, app_cfg: AppConfig):
        super().__init__()
        self.app_cfg = app_cfg

    def run(self):
        try:
            self.log_signal.emit("开始连接甲骨文 API 并进行免费额度体检...", "INFO")
            svc = OciService(self.app_cfg)
            info = svc.preflight_check(lambda msg, lvl="INFO": self.log_signal.emit(msg, lvl))
            existing_text = (
                f"是（{info['existing'].display_name}）" if info["existing"] else "无，可以开始抢机"
            )
            msg = (
                f"体检通过！\n"
                f"家乡区域：{info['home_region']}\n"
                f"可用区数量：{len(info['ad_names'])}\n"
                f"目标镜像：{info['image_name']}\n"
                f"已用存储：{info['used_gb']} GB / 200 GB\n"
                f"已有 A1 实例：{existing_text}"
            )
            self.done_signal.emit(True, msg, "")
        except Exception as e:
            short, detail = format_error(e)
            self.log_signal.emit(f"体检失败：{short}\n{detail}", "ERROR")
            self.done_signal.emit(False, short, detail)


class GrabWorker(QThread):
    log_signal = Signal(str, str)
    status_signal = Signal(str)
    success_signal = Signal(dict)
    stopped_signal = Signal(str)

    def __init__(self, app_cfg: AppConfig):
        super().__init__()
        self.app_cfg = app_cfg
        self._stop_flag = False

    def request_stop(self):
        self._stop_flag = True

    def _sleep_interruptible(self, seconds: int, prefix: str) -> bool:
        deadline = time.monotonic() + seconds
        while not self._stop_flag:
            rem = int(deadline - time.monotonic())
            if rem <= 0:
                return True
            self.status_signal.emit(f"{prefix}（剩余 {rem} 秒）")
            time.sleep(0.5)
        return False

    def run(self):
        if self.app_cfg.prevent_sleep:
            set_prevent_sleep(True)
            self.log_signal.emit("已开启防休眠保护。", "INFO")

        try:
            raw_ssh = self.app_cfg.ssh_priv_path.strip()
            ssh_priv = (
                Path(os.path.expanduser(raw_ssh))
                if raw_ssh
                else (Path.home() / ".ssh" / "oracle-a1")
            )
            ssh_pub_text = ensure_ssh_keypair(ssh_priv)
            self.log_signal.emit(f"SSH 密钥已就绪：{ssh_priv}", "INFO")

            self.status_signal.emit("正在初始化与环境体检...")
            svc = OciService(self.app_cfg)
            info = svc.preflight_check(lambda msg, lvl="INFO": self.log_signal.emit(msg, lvl))

            found_inst = info["existing"]
            if found_inst:
                self.log_signal.emit("户头里已存在 A1 实例，直接认领并获取登录信息。", "SUCCESS")

            attempts = info["attempts"]
            image_id = info["image_id"]
            round_num = 0
            rate_limit_streak = 0

            while not found_inst and not self._stop_flag:
                round_num += 1
                self.log_signal.emit(f"========== 第 {round_num} 轮开始 ==========", "INFO")

                for idx, attempt in enumerate(attempts):
                    if self._stop_flag:
                        break
                    self.status_signal.emit(
                        f"第 {round_num} 轮：正在尝试 {attempt['ad']} | {attempt['label']} ..."
                    )
                    self.log_signal.emit(f"尝试 {attempt['ad']} | {attempt['label']} ...", "INFO")

                    sleep_sec = random.randint(60, 105)
                    try:
                        found_inst = svc.launch_instance(attempt, image_id, ssh_pub_text)
                        break
                    except oci.exceptions.ServiceError as se:
                        err_text = f"[{se.status} {se.code}] {se.message}"
                        if se.status == 500 and re.search(
                            r"Out of (host )?capacity", se.message or "", re.I
                        ):
                            rate_limit_streak = 0
                            self.log_signal.emit("  -> 暂无库存（Out of capacity）", "INFO")
                        elif se.status == 429 or se.code == "TooManyRequests":
                            rate_limit_streak += 1
                            sleep_sec = min(300 * rate_limit_streak, 900)
                            self.log_signal.emit(
                                f"  -> 触发 429 限流（第 {rate_limit_streak} 次），退避 {sleep_sec} 秒",
                                "WARN",
                            )
                        elif se.code == "LimitExceeded":
                            self.log_signal.emit("  -> 触发额度上限，复查是否已生成实例...", "WARN")
                            found_inst = svc.find_existing_a1()
                            if found_inst:
                                self.log_signal.emit("  -> 复查命中已有 A1 实例！", "SUCCESS")
                                break
                            self.log_signal.emit(f"  -> 确认超出账户额度上限，停止重试：{err_text}", "ERROR")
                            self.stopped_signal.emit("触发免费额度上限，已自动停止")
                            return
                        elif se.status in (400, 401, 404) or se.code in (
                            "NotAuthenticated",
                            "NotAuthorizedOrNotFound",
                            "InvalidParameter",
                        ):
                            self.log_signal.emit(f"  -> 不可重试的配置/权限错误，脚本停止：{err_text}", "ERROR")
                            self.stopped_signal.emit("配置或权限错误，已自动停止")
                            return
                        else:
                            self.log_signal.emit(f"  -> 服务端返回错误：{err_text}", "WARN")
                    except (oci.exceptions.RequestException, TimeoutError, ConnectionError) as ne:
                        self.log_signal.emit(f"  -> 网络超时/闪断（{ne}），复查是否生成幽灵实例...", "WARN")
                        try:
                            found_inst = svc.find_existing_a1()
                            if found_inst:
                                self.log_signal.emit("  -> 复查发现实例其实已创建成功！", "SUCCESS")
                                break
                        except Exception:
                            pass
                    except Exception as ex:
                        self.log_signal.emit(f"  -> 未知异常：{ex}", "WARN")

                    if idx < len(attempts) - 1:
                        if not self._sleep_interruptible(sleep_sec, f"第 {round_num} 轮间隔等待"):
                            break

                if not found_inst and not self._stop_flag:
                    round_sleep = random.randint(150, 210)
                    self.log_signal.emit(f"第 {round_num} 轮结束，随机休眠 {round_sleep} 秒...", "INFO")
                    self._sleep_interruptible(round_sleep, f"第 {round_num} 轮结束休眠")

            if self._stop_flag and not found_inst:
                self.log_signal.emit("已手动停止抢机。", "INFO")
                self.stopped_signal.emit("已手动停止")
                return

            play_success_beep()
            self.log_signal.emit(
                f"🎉 抢机成功！实例 ID：{found_inst.id} | 初始状态：{found_inst.lifecycle_state}",
                "SUCCESS",
            )
            state = found_inst.lifecycle_state
            for _ in range(40):
                if state == "RUNNING" or self._stop_flag:
                    break
                if not self._sleep_interruptible(10, f"已抢到！等待开机（当前：{state}）"):
                    break
                try:
                    state = svc.compute.get_instance(found_inst.id).data.lifecycle_state
                    self.log_signal.emit(f"  状态轮询：{state}", "INFO")
                except Exception:
                    self.log_signal.emit("  状态查询短暂失败，10 秒后重试...", "WARN")

            public_ip = ""
            if state == "RUNNING":
                for _ in range(6):
                    if self._stop_flag:
                        break
                    try:
                        public_ip = svc.get_public_ip(found_inst.id)
                        if public_ip:
                            break
                    except Exception:
                        pass
                    self._sleep_interruptible(5, "正在获取公网 IP")

            ssh_user = "opc" if "Oracle Linux" in self.app_cfg.os_choice else "ubuntu"
            ssh_cmd = (
                f'ssh -i "{ssh_priv}" {ssh_user}@{public_ip}'
                if public_ip
                else "（公网 IP 尚未就绪，请登录甲骨文控制台查看）"
            )
            summary = (
                "============================================================\n"
                "A1 实例已到手（Always Free）\n"
                f"实例 ID ：{found_inst.id}\n"
                f"当前状态：{state}\n"
                f"公网 IP ：{public_ip or '请前往控制台查看'}\n"
                f"登录命令：{ssh_cmd}\n"
                f"私钥位置：{ssh_priv}\n"
                "============================================================\n"
            )
            RESULT_FILE.parent.mkdir(parents=True, exist_ok=True)
            RESULT_FILE.write_text(summary, encoding="utf-8")
            self.log_signal.emit(f"结果已保存至：{RESULT_FILE}", "SUCCESS")

            ok, push_msg = send_webhook(
                self.app_cfg.notify_type,
                self.app_cfg.notify_url,
                "甲骨文 A1 抢机成功",
                f"IP: {public_ip or '待查看'} | 状态: {state} | ID: {found_inst.id}",
            )
            if self.app_cfg.notify_type != "不启用":
                self.log_signal.emit(f"Webhook 通知：{push_msg}", "INFO" if ok else "WARN")

            self.success_signal.emit(
                {
                    "id": found_inst.id,
                    "state": state,
                    "ip": public_ip,
                    "ssh_cmd": ssh_cmd,
                    "summary": summary,
                }
            )
            self.stopped_signal.emit("抢机成功！")
        except Exception as e:
            short, detail = format_error(e)
            self.log_signal.emit(f"运行异常终止：{short}\n{detail}", "ERROR")
            self.stopped_signal.emit(f"异常终止：{short}")
        finally:
            if self.app_cfg.prevent_sleep:
                set_prevent_sleep(False)
