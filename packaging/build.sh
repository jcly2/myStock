#!/usr/bin/env bash
# Windows용 설치 파일을 만든다. Ubuntu(WSL 포함)에서 실행한다.
#   sudo apt install gcc-mingw-w64-x86-64 nsis    그리고 uv 설치
#   bash packaging/build.sh
set -euo pipefail
VERSION=0.2.0
HERE=$(cd "$(dirname "$0")" && pwd); ROOT=$(dirname "$HERE")
BUILD=${BUILD:-/tmp/mystock-build}; OUT=${OUT:-$ROOT/dist}
STAGE=$BUILD/stage
rm -rf "$BUILD"; mkdir -p "$STAGE/app" "$OUT"

# 1) Windows용 Python
uv python install -q --install-dir "$BUILD/py" cpython-3.12-windows-x86_64-none
cp -r "$BUILD"/py/cpython-3.12.*-windows-x86_64-none "$STAGE/python"
rm -f "$STAGE/python/python"  # Linux에서만 의미 있는 링크
cd "$STAGE/python"
rm -rf tcl include libs share Scripts Lib/test Lib/idlelib Lib/tkinter Lib/turtledemo Lib/ensurepip \
       Lib/site-packages/* DLLs/tcl* DLLs/tk* DLLs/_tkinter* DLLs/_test* EXTERNALLY-MANAGED Lib/EXTERNALLY-MANAGED

# 2) uv.lock에 고정된 버전의 Windows용 패키지
SITE=$STAGE/python/Lib/site-packages
(cd "$ROOT" && uv export -q --frozen --no-dev --no-emit-project -o "$BUILD/requirements.txt" >/dev/null)
uv pip install -q --target "$SITE" --python-platform x86_64-pc-windows-msvc --python-version 3.12 \
   --only-binary :all: --no-binary proxy-tools --link-mode copy -r "$BUILD/requirements.txt"
rm -rf "$SITE"/{share,bin,etc} "$SITE"/pyarrow/{include,tests,src} "$SITE"/plotly/labextension \
       "$SITE"/webview/lib/pywebview-android.jar \
       "$SITE"/{pandas,numpy}/tests
find "$SITE/pyarrow" -name '*.lib' -delete
# VC++ 재배포 패키지가 없는 PC에서도 돌도록 런타임을 python.exe 옆에 둔다
cp "$SITE"/numpy.libs/msvcp140-*.dll "$STAGE/python/msvcp140.dll"
cp "$SITE/webview/lib/runtimes/win-x64/native/WebView2Loader.dll" "$STAGE/python/"

# 3) 앱과 실행기
cp "$ROOT/app.py" "$ROOT/launch.py" "$HERE/myStock.ico" "$STAGE/app/"
mkdir "$STAGE/app/mystock"; cp "$ROOT"/mystock/*.py "$STAGE/app/mystock/"
uv run -q --no-project --python 3.12 python -m compileall -q --invalidation-mode unchecked-hash \
   -s "$STAGE" "$STAGE/python/Lib" "$STAGE/app" || true
cd "$HERE"
x86_64-w64-mingw32-windres launcher.rc "$BUILD/res.o"
x86_64-w64-mingw32-gcc -municode -mwindows -O2 -s -static launcher.c "$BUILD/res.o" -o "$STAGE/myStock.exe"

# 4) 설치 파일
makensis -V2 -INPUTCHARSET UTF8 -DSTAGE="$STAGE" -DVERSION=$VERSION -DOUT="$OUT/myStock-Setup.exe" installer.nsi
ls -lh "$OUT/myStock-Setup.exe"
