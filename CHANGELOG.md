HaiT C3 v1.0.0 (2026-12-22)
========================
* 本次新增（C3）
  * 接入 SRNav C3 基础集成与开机启动
  * 内置 discovery_daemon、srnav_bridge 及自启动
  * C3 在 WiFi 就绪后发出 UDP 广播，并支持 SR ACK（保留原 UDP 检测）
  * 启动界面：启用 SR 与 HaiT AR 图标（保留稳定版直线进度条）
  * 右上角 Experimental Mode 按钮：SR 与 HaiT AR 图标，常规与实验模式配色有区分，放大至 192px，无底色
  * 设置左下角 Home 图标：原标点图标换成 SR 与 HaiT AR 图标
  * 在线更新源切换至 CNB：https://cnb.cool/zyswht/openpilot（分支 c3）