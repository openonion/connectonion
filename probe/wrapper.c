/* A desktop entry like many Windows products have: chrome.exe starts a helper, the helper starts the browser.
   Built twice: plain, and with -DFORWARD, which hands on the C runtime's inherited descriptors. */
#define UNICODE
#include <windows.h>
#include <stdio.h>
int wmain(int argc, wchar_t **argv) {
  static wchar_t root[4096], cmd[32768];
  GetModuleFileNameW(NULL, root, 4096); *(wcsrchr(root, L'\\')+1) = 0;
  wchar_t *args = GetCommandLineW();
  if (*args == L'"') { args++; while (*args && *args != L'"') args++; if (*args) args++; } else while (*args && *args != L' ') args++;
  wchar_t py[2048]; GetEnvironmentVariableW(L"HELPER_PYTHON", py, 2048);
  _snwprintf(cmd, 32768, L"\"%ls\" \"%lshelper.py\" %ls", py, root, args);
  STARTUPINFOW s = {sizeof s}, mine = {sizeof mine}; PROCESS_INFORMATION p;
  GetStartupInfoW(&mine);
#ifdef FORWARD
  s.cbReserved2 = mine.cbReserved2; s.lpReserved2 = mine.lpReserved2;
#endif
  if (!CreateProcessW(NULL, cmd, NULL, NULL, TRUE, 0, NULL, NULL, &s, &p)) return 126;
  WaitForSingleObject(p.hProcess, INFINITE); DWORD r = 126; GetExitCodeProcess(p.hProcess, &r); return (int)r;
}
