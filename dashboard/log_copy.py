"""Copy-only log control: log text is never rendered as visible content."""
import json
import streamlit.components.v1 as components


def copy_log(text):
    payload = json.dumps(text,ensure_ascii=True).replace('<','\\u003c')
    components.html('''<button id="copy" style="background:#232729;color:#eeeae2;border:1px solid #424844;border-radius:8px;padding:8px 12px;cursor:pointer">터미널 로그 복사</button>
<span id="status" role="status" style="font:12px sans-serif;color:#bdb8ad;margin-left:10px"></span>
<script>const text='''+payload+''';document.getElementById('copy').onclick=async()=>{
const status=document.getElementById('status');
try{await navigator.clipboard.writeText(text);status.textContent='복사됨';}
catch(error){const area=document.createElement('textarea');area.value=text;area.style.cssText='position:fixed;left:-9999px';document.body.append(area);area.select();const ok=document.execCommand('copy');area.remove();status.textContent=ok?'복사됨':'복사 권한을 허용해주세요';}
};</script>''',height=45)
