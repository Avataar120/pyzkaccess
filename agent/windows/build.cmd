@echo off
rem Builds zkenroll-agent.exe with the C# compiler shipped with Windows (.NET Framework 4.x).
rem Nothing else is needed: the ZKTeco SDK is loaded when the agent runs, not when it is built.
setlocal
cd /d "%~dp0"
set CSC=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe
if not exist "%CSC%" (echo C# compiler not found: %CSC% & exit /b 1)
"%CSC%" /nologo /optimize+ /platform:x64 /target:winexe /out:zkenroll-agent.exe ^
  /reference:System.Windows.Forms.dll /reference:System.Drawing.dll ZkEnrollAgent.cs
if errorlevel 1 exit /b 1
echo Built zkenroll-agent.exe
