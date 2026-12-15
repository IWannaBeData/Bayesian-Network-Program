/* Open Source Bayesian Network.exe
 *
 * A very small starter. It runs the Python that sits next to it:
 *     runtime\pythonw.exe  app\run_dwm.pyw  <whatever was passed to this exe>
 * Nothing is installed and nothing is written outside this folder by the starter.
 *
 * Build (on Linux with mingw-w64):
 *     x86_64-w64-mingw32-windres launcher.rc -O coff -o launcher_res.o
 *     x86_64-w64-mingw32-gcc -O2 -s -static -municode -mwindows launcher.c launcher_res.o -o "Open Source Bayesian Network.exe"
 */
#include <windows.h>
#include <wchar.h>

#define BIG 32768

static void fail(const wchar_t *msg)
{
    MessageBoxW(NULL, msg, L"Open Source Bayesian Network", MB_OK | MB_ICONERROR);
}

int WINAPI wWinMain(HINSTANCE inst, HINSTANCE prev, LPWSTR args, int show)
{
    static wchar_t exe[BIG], dir[BIG], py[BIG], script[BIG], cmd[BIG * 2];
    wchar_t *slash;
    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    DWORD waited, code = 0;

    (void)inst; (void)prev; (void)show;
    if (!GetModuleFileNameW(NULL, exe, BIG)) {
        fail(L"Could not find where this program is stored.");
        return 2;
    }
    wcscpy(dir, exe);
    slash = wcsrchr(dir, L'\\');
    if (slash) *slash = 0;
    _snwprintf(py, BIG, L"%ls\\runtime\\pythonw.exe", dir);
    _snwprintf(script, BIG, L"%ls\\app\\run_dwm.pyw", dir);
    if (GetFileAttributesW(py) == INVALID_FILE_ATTRIBUTES || GetFileAttributesW(script) == INVALID_FILE_ATTRIBUTES) {
        fail(L"Part of the program is missing.\n\n"
             L"\"Open Source Bayesian Network.exe\" must stay in its folder, next to the \"runtime\" and \"app\" folders. "
             L"To put it somewhere else, move the whole folder, or make a shortcut to this file.");
        return 2;
    }
    /* keep a Python installed elsewhere on this computer from interfering */
    SetEnvironmentVariableW(L"PYTHONHOME", NULL);
    SetEnvironmentVariableW(L"PYTHONPATH", NULL);
    SetEnvironmentVariableW(L"PYTHONSTARTUP", NULL);
    SetEnvironmentVariableW(L"PYTHONNOUSERSITE", L"1");
    SetEnvironmentVariableW(L"DWM_LAUNCHER", exe);
    SetEnvironmentVariableW(L"DWM_HOME", dir);

    _snwprintf(cmd, BIG * 2, L"\"%ls\" \"%ls\" %ls", py, script, args ? args : L"");
    ZeroMemory(&si, sizeof(si));
    si.cb = sizeof(si);
    if (!CreateProcessW(py, cmd, NULL, NULL, FALSE, 0, NULL, NULL, &si, &pi)) {
        fail(L"Windows would not start the program's Python (runtime\\pythonw.exe).\n\n"
             L"If security software blocked it, allow this folder and try again, "
             L"or use \"Start Open Source Bayesian Network.bat\" in the same folder.");
        return 3;
    }
    /* if it dies straight away, say so instead of doing nothing */
    waited = WaitForSingleObject(pi.hProcess, 8000);
    if (waited == WAIT_OBJECT_0 && GetExitCodeProcess(pi.hProcess, &code) && code != 0) {
        fail(L"The program stopped while starting.\n\n"
             L"Details, if any were recorded, are in:\n%APPDATA%\\OpenSourceBayesianNetwork\\startup-error.txt\n\n"
             L"\"Start with a console (troubleshooting).bat\" in this folder shows the full message.");
    }
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return 0;
}
