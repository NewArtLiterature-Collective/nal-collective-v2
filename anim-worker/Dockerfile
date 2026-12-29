# anim-worker 制作镜像。基础系统与 Claude 沙箱一致（Ubuntu 24.04、ffmpeg 6.1、Noto CJK 字体），
# Python 包锁定到沙箱里的版本：同样的镜头素材进来，服务器和沙箱合成出的成片应一帧不差。
FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 TZ=Asia/Singapore
RUN apt-get update && apt-get install -y --no-install-recommends \
      python3 python3-pip ffmpeg fonts-noto-cjk fonts-noto-cjk-extra ca-certificates tzdata \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt /app/requirements.txt
RUN pip3 install --no-cache-dir --break-system-packages -r /app/requirements.txt
COPY . /app
WORKDIR /work
ENV ANIM_WORK=/work
ENTRYPOINT ["bash", "/app/pipeline/run_book.sh"]
