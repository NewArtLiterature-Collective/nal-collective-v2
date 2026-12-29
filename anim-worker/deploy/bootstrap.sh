#!/usr/bin/env bash
# anim-worker 服务器初始化（Ubuntu 26.04，阿里云新加坡轻量服务器）。以 root 运行一次即可，重复运行无害。
# 做的事：系统更新、4 GB 交换空间、时区、Docker（Ubuntu 官方源）、运行用户 anim、GitHub 只读部署密钥。
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "请用 root 运行：sudo bash bootstrap.sh"; exit 1; }

echo "== 1/5 系统更新"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get upgrade -yq
apt-get install -yq ca-certificates curl git jq htop unattended-upgrades

echo "== 2/5 交换空间（4 GB 内存，合成视频时防止内存不够）"
if ! swapon --show | grep -q /swapfile; then
  fallocate -l 4G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
  grep -q /swapfile /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi
timedatectl set-timezone Asia/Singapore || true

echo "== 3/5 Docker"
if ! command -v docker >/dev/null; then
  apt-get install -yq docker.io docker-compose-v2 || apt-get install -yq docker.io docker-compose
fi
systemctl enable --now docker
cat > /etc/docker/daemon.json <<'EOF'
{"log-driver": "json-file", "log-opts": {"max-size": "20m", "max-file": "5"}}
EOF
systemctl restart docker

echo "== 4/5 运行用户 anim"
id anim >/dev/null 2>&1 || useradd -m -s /bin/bash anim
usermod -aG docker anim
install -d -o anim -g anim -m 700 /home/anim/.ssh
install -d -o anim -g anim /srv/anim /srv/anim/work

echo "== 5/5 GitHub 只读部署密钥"
KEY=/home/anim/.ssh/github_deploy
if [ ! -f "$KEY" ]; then
  sudo -u anim ssh-keygen -t ed25519 -N "" -C "anim-worker deploy key" -f "$KEY" -q
fi
sudo -u anim tee /home/anim/.ssh/config >/dev/null <<EOF
Host github.com
  IdentityFile $KEY
  IdentitiesOnly yes
  StrictHostKeyChecking accept-new
EOF
chmod 600 /home/anim/.ssh/config

echo
echo "=================== 完成 ==================="
docker --version; docker compose version 2>/dev/null || true
free -h | head -2
echo
echo "请把下面这一行（部署公钥）添加到 GitHub 仓库 nal-collective-v2 → Settings → Deploy keys，"
echo "标题写 anim-worker，不要勾选 Allow write access："
echo
cat "$KEY.pub"
