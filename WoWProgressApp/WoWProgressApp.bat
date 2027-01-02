@echo off
set "PYW=C:\Users\Pablo\AppData\Local\Programs\Python\Python312\pythonw.exe"
if exist "%PYW%" (
    start "" "%PYW%" "%~dp0app.pyw"
) else (
    start "" pythonw "%~dp0app.pyw"
)
