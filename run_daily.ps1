# 卫星导航情报日报 定时入口脚本
# 任务计划程序每天 07:30 调用本脚本: 切到项目目录运行 main.py，日志按天重定向
Set-Location -LiteralPath $PSScriptRoot
$env:PYTHONIOENCODING = "utf-8"
# PS5 按 [Console]::OutputEncoding(默认GBK) 解码 python 输出会造成乱码, 显式改 UTF-8
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
# 任务计划程序启动的会话可能不继承用户环境变量，从注册表直读用户级 API Key
if (-not $env:ZHIPU_API_KEY) {
    $v = (Get-ItemProperty -Path "HKCU:\Environment" -Name "ZHIPU_API_KEY" -ErrorAction SilentlyContinue).ZHIPU_API_KEY
    if ($v) { $env:ZHIPU_API_KEY = $v }
}
if (-not $env:ZHIPU_API_KEY) { Set-Content -Path "run_last_error.txt" -Value "ZHIPU_API_KEY 未设置" }
# 重定向输出写为 UTF-8 with BOM（PS5.1 的 'utf8' 自带 BOM），跨机器查看不乱码
$PSDefaultParameterValues['Out-File:Encoding'] = 'utf8'
$today = Get-Date -Format "yyyyMMdd"
python -u main.py *> "run_$today.log"
