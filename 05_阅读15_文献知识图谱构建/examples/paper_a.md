# 轻量检测器的两条改进线索

YOLOv9 在 COCO 数据集上达到 53.0 AP，比 YOLOv8 高 1.1 AP。YOLOv9 采用可编程梯度信息（PGI）与 GELAN，以缓解深层网络的信息丢失。

YOLOv10 优于 YOLOv9，在 COCO 数据集上达到 53.4 AP，并使用一致双分配（CDA）去掉 NMS 后处理延迟。

本文的数据集划分沿用 COCO 的官方划分，评价指标为 AP 与 FPS。
