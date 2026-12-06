@echo off
chcp 65001 >nul
title EMS 标签打印 - 清空旧队列后启动
cd /d "%~dp0"
echo === 清空服务器待打旧标签，再启动助手（只打新满箱）===
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0\label_print_agent.ps1"
pause
