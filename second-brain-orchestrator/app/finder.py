import asyncio
import sys
from pathlib import Path


class FolderPicker:
    def __init__(self):
        self.lock = asyncio.Lock()

    async def choose(self):
        async with self.lock:
            return await self._choose()

    async def _choose(self):
        if sys.platform != "darwin":
            raise RuntimeError("Finder folder selection is only available on macOS.")
        process = await asyncio.create_subprocess_exec(
            "/usr/bin/osascript", "-l", "JavaScript", "-e", '''ObjC.import('AppKit');
ObjC.import('Foundation');
const app = $.NSApplication.sharedApplication;
app.setActivationPolicy($.NSApplicationActivationPolicyAccessory);
app.activateIgnoringOtherApps(true);
const panel = $.NSOpenPanel.openPanel;
panel.canChooseDirectories = true;
panel.canChooseFiles = false;
panel.allowsMultipleSelection = false;
panel.message = $('Second Brain에서 작업할 폴더를 선택하세요');
panel.level = $.NSFloatingWindowLevel;
panel.makeKeyAndOrderFront(null);
panel.runModal === $.NSModalResponseOK ? ObjC.unwrap(panel.URL.path) : '__CANCELLED__';''',
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=180)
        except (asyncio.TimeoutError, asyncio.CancelledError) as exc:
            if process.returncode is None:
                process.kill()
            await process.communicate()
            if isinstance(exc, asyncio.CancelledError):
                raise
            raise RuntimeError('폴더 선택 시간이 초과되었습니다. 다시 선택해주세요.') from None
        if process.returncode:
            if b'(-128)' in stderr:
                return None
            raise RuntimeError('Finder 선택 창을 열지 못했습니다. macOS 자동화 설정에서 실행 앱의 Finder 제어 권한을 확인해주세요.')
        chosen = stdout.decode("utf-8").strip()
        if chosen == '__CANCELLED__':
            return None
        if not chosen:
            raise RuntimeError('폴더 선택 결과를 받지 못했습니다.')
        path = Path(chosen).resolve()
        if not path.is_dir():
            raise RuntimeError("The selected folder is not available.")
        return path
