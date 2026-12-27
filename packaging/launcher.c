/* myStock.exe: 같은 폴더의 python\pythonw.exe로 app\launch.py를 실행한다. */
#include <windows.h>
#include <wchar.h>

static int fail(const wchar_t *msg) {
    MessageBoxW(NULL, msg, L"myStock", MB_ICONERROR);
    return 1;
}

int WINAPI wWinMain(HINSTANCE inst, HINSTANCE prev, LPWSTR args, int show) {
    static wchar_t dir[4096], cmd[16384];
    DWORD n = GetModuleFileNameW(NULL, dir, 4096);
    if (n == 0 || n >= 4096) return fail(L"설치 경로를 확인할 수 없습니다.");
    *wcsrchr(dir, L'\\') = 0;
    _snwprintf(cmd, 16383, L"\"%ls\\python\\pythonw.exe\" -s -E \"%ls\\app\\launch.py\" %ls", dir, dir, args);

    AllowSetForegroundWindow(ASFW_ANY); /* 이미 켜진 창을 앞으로 가져올 수 있게 한다 */
    STARTUPINFOW si = { sizeof si };
    PROCESS_INFORMATION pi;
    if (!CreateProcessW(NULL, cmd, NULL, NULL, FALSE, 0, NULL, dir, &si, &pi))
        return fail(L"프로그램 파일이 없거나 손상되었습니다. 다시 설치해 주세요.");
    CloseHandle(pi.hThread);
    if (wcsstr(args, L"--quit")) WaitForSingleObject(pi.hProcess, 20000);
    else {
        /* 바로 죽으면 사용자가 알 수 있게 알린다. 정상 종료(0)는 이미 실행 중인 경우다. */
        DWORD code = 0;
        if (WaitForSingleObject(pi.hProcess, 15000) == WAIT_OBJECT_0
            && GetExitCodeProcess(pi.hProcess, &code) && code != 0)
            fail(L"시작하지 못했습니다.\n%LOCALAPPDATA%\\myStock 폴더의 window.log와 mystock.log를 확인해 주세요.");
    }
    CloseHandle(pi.hProcess);
    return 0;
}
