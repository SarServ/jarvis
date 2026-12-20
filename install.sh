#!/bin/bash
# JARVIS Installer — KDE Plasma (KWin) на Linux
# Supports: Arch/CachyOS/Manjaro, Debian/Ubuntu, Fedora
# Usage: bash install.sh

set -e

echo "==================================="
echo "  JARVIS Voice Assistant (KDE)"
echo "==================================="
echo ""

# Определяем ОС — поддерживается только Linux с KDE Plasma
OS="unknown"
if [[ "$OSTYPE" == "linux-gnu"* ]]; then
    OS="linux"
else
    echo "❌ Неподдерживаемая ОС: $OSTYPE"
    echo "   JARVIS работает только на Linux с KDE Plasma (KWin)."
    exit 1
fi

echo "🖥️  Платформа: $OS"

# Определяем дистрибутив Linux
DISTRO="unknown"
if [[ "$OS" == "linux" ]]; then
    if command -v pacman &> /dev/null; then
        DISTRO="arch"
    elif command -v apt &> /dev/null; then
        DISTRO="debian"
    elif command -v dnf &> /dev/null; then
        DISTRO="fedora"
    fi
fi

install_arch() {
    echo "📦 Установка зависимостей (Arch/Manjaro/CachyOS)..."
    sudo pacman -S --needed python python-pip portaudio python-pyaudio \
        ydotool xdotool mpv spectacle wl-clipboard \
        tesseract tesseract-data-rus tesseract-data-eng --noconfirm || true
}

install_debian() {
    echo "📦 Установка зависимостей (Debian/Ubuntu)..."
    sudo apt update
    sudo apt install -y python3 python3-pip python3-venv python3-dev \
        portaudio19-dev python3-pyaudio \
        libnotify-bin xdotool ydotool spectacle mpv wl-clipboard \
        tesseract-ocr tesseract-ocr-rus tesseract-ocr-eng || true
}

install_fedora() {
    echo "📦 Установка зависимостей (Fedora)..."
    sudo dnf install -y python3 python3-pip gcc python3-devel portaudio-devel \
        libnotify xdotool ydotool spectacle mpv wl-clipboard \
        tesseract tesseract-langpack-rus tesseract-langpack-eng || true
}

# ── Системные зависимости ──
case "$DISTRO" in
    arch)   install_arch ;;
    debian) install_debian ;;
    fedora) install_fedora ;;
    *)      echo "⚠️  Неизвестный дистрибутив, пропускаем системные пакеты" ;;
esac

# ── Python окружение ──
# PEP 668 (Debian 12+/Fedora/Arch): ставить в системный python нельзя,
# поэтому venv создаётся всегда. Флаг --venv сохранён для совместимости.
if [[ "$1" == "--venv" ]]; then
    echo "ℹ️  Флаг --venv больше не нужен: venv создаётся всегда."
fi
if [[ ! -d venv ]]; then
    echo ""
    echo "🐍 Создание виртуального окружения..."
    python3 -m venv venv
fi
# shellcheck disable=SC1091
source venv/bin/activate

echo ""
echo "🐍 Установка Python пакетов..."
pip install --upgrade pip
# CPU-сборка torch (без этого PyPI тянет CUDA-зависимости ~2.5GB);
# остальные зависимости ставятся из pyproject.toml одной командой ниже.
pip install torch --index-url https://download.pytorch.org/whl/cpu
# Сам пакет + все зависимости (pydantic, scikit-learn, rapidfuzz, openai, ...)
# — в venv/bin появляется бинарь `jarvis`
pip install -e .

# ── Директории ──
echo ""
echo "📁 Создание директорий..."
mkdir -p models logs data

# ── Конфиг ──
if [[ ! -f config.yaml && -f config.example.yaml ]]; then
    cp config.example.yaml config.yaml
    echo "⚙️  Создан config.yaml из config.example.yaml — заполни ключи LLM."
fi

# ── Модели ──
echo ""
if [[ "$*" == *"--with-models"* || "$*" == *"--all"* ]]; then
    echo "📥 Автоматическая загрузка моделей..."
    python3 -m jarvis setup || true
else
    echo "📥 Модель Silero TTS ставится интерактивно: source venv/bin/activate && jarvis setup"
    echo "   (скачает модель Silero v5, либо передай флаг --all при установке)"
fi

echo ""
echo "✅ Установка завершена!"
echo ""
echo "Для запуска:"
echo "  source venv/bin/activate"
echo "  jarvis run"
echo ""
echo "Для настройки отредактируйте config.yaml"
