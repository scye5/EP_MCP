@echo off
uv run --script "%~dp0ep_authorize.py" --renew %*
set "EP_EXIT_CODE=%ERRORLEVEL%"
pause
exit /b %EP_EXIT_CODE%
