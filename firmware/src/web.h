#pragma once
// Página de status e configuração (UTF-8), pensada para o celular. As senhas nunca vão para o navegador.
// O começo e o fim ficam na flash; só o miolo, com os valores atuais, é montado na RAM.
#include <Arduino.h>

#include "config.h"
#include "version.h"

static const char PAGE_HEAD[] PROGMEM = R"HTML(<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="dark">
<title>Tally</title><style>
*{box-sizing:border-box}
body{margin:0;background:#12141a;color:#eef0f4;font:16px/1.4 system-ui,sans-serif}
main{max-width:30em;margin:auto;padding:12px}
section,details{background:#1c1f28;border-radius:14px;padding:14px 16px;margin:12px 0}
h2{font-size:1.1em;margin:0}
summary{font-weight:600;cursor:pointer}
label{display:block;margin-top:14px;font-weight:600}
input,select{width:100%;margin-top:4px;padding:12px;font-size:16px;border-radius:10px;border:1px solid #3a3f4d;background:#12141a;color:inherit}
input[type=checkbox]{width:auto;margin-right:8px}
input[type=range]{padding:10px 0;border:0;background:none;accent-color:#2563eb}
.h{display:block;color:#9aa1b2;font-weight:400;font-size:.88em;margin:6px 0 0}
button{font-size:15px;border:0;border-radius:10px;padding:10px 14px;background:#2d3240;color:inherit;margin:8px 6px 0 0}
.save{width:100%;padding:16px;font-size:17px;font-weight:700;background:#2563eb;margin:4px 0}
#card{border-radius:14px;padding:22px 12px;text-align:center;background:#3a3f4d}
#card b{display:block;font-size:2.2em;line-height:1.1}
#card.pgm{background:#c62828}#card.pvw{background:#2e7d32}#card.warn{background:#f2c200;color:#111}
#card.nob{background:#ad1457}#card.now{background:#1565c0}
.btn{display:block;text-align:center;text-decoration:none;font-weight:700;color:#fff;background:#2563eb;border-radius:10px;padding:12px;margin-top:10px}
[hidden]{display:none!important}
table{width:100%;border-collapse:collapse;font-size:.9em;margin-top:8px}
td{padding:6px 0;border-bottom:1px solid #2d3240;vertical-align:top}td+td{text-align:right;padding-left:8px}
</style></head><body><main>
)HTML";

static const char PAGE_TAIL[] PROGMEM = R"HTML(
<details><summary>O que as cores significam</summary><table>
<tr><td>Vermelho</td><td>no ar (programa)</td></tr>
<tr><td>Verde</td><td>próxima (preview)</td></tr>
<tr><td>Apagado</td><td>câmera livre</td></tr>
<tr><td>Amarelo piscando</td><td>o hub parou de enviar</td></tr>
<tr><td>Rosa piscando</td><td>não achou o hub</td></tr>
<tr><td>Azul piscando</td><td>sem Wi-Fi</td></tr>
<tr><td>Branco fixo</td><td>configuração ou atualização</td></tr>
</table></details>
<details><summary>Diagnóstico</summary><table id="diag"></table></details>
</main><script>
const $=i=>document.getElementById(i);
const T={pgm:['NO AR','pgm'],pvw:['PREVIEW','pvw'],off:['LIVRE',''],semcamera:['SEM CÂMERA',''],
semhub:['HUB PARADO','warn'],semcentral:['SEM HUB','nob'],semwifi:['SEM WI-FI','now']};
async function u(){try{const d=await(await fetch('/status')).json(),[t,c]=T[d.estado];
$('card').className=c;$('st').textContent=t;$('sub').textContent=d.resumo;
$('vertext').textContent='Versão '+d.versao+(d.nova?' · há versão nova: '+d.nova:d.comparado?' · em dia':' · sem hub para comparar');
$('verbtn').hidden=!d.nova;$('verbtn').href=d.paginahub;
const tb=$('diag');tb.textContent='';for(const[k,v]of Object.entries(d.diag)){const r=tb.insertRow();r.insertCell().textContent=k;r.insertCell().textContent=v}}
catch(e){$('card').className='';$('st').textContent='SEM RESPOSTA';$('sub').textContent='Confira se o celular está na mesma rede do tally.'}
setTimeout(u,2000)}u();
document.querySelectorAll('[data-s]').forEach(b=>b.onclick=()=>{$('ssid').value=b.dataset.s;$('pass').focus()});
document.querySelectorAll('[data-led]').forEach(b=>b.onclick=()=>fetch('/testled?n='+b.dataset.led,{method:'POST'}));
document.querySelectorAll('[data-bri]').forEach(r=>{r.oninput=()=>$(r.dataset.bri).textContent=r.value+'%';
r.onchange=()=>fetch('/testled?b1='+$('b1').value+'&b2='+$('b2').value,{method:'POST'})});
</script></body></html>
)HTML";

inline String htmlEscape(const char* s) {
  String out;
  for (; *s; ++s) {
    switch (*s) {
      case '&': out += F("&amp;"); break;
      case '<': out += F("&lt;"); break;
      case '>': out += F("&gt;"); break;
      case '"': out += F("&quot;"); break;
      case '\'': out += F("&#39;"); break;
      default: out += *s;
    }
  }
  return out;
}

// 'extra' são atributos do <input> (teclado do celular, id).
inline void addInput(String& p, const __FlashStringHelper* label, const char* field, const char* value, int maxLen,
                     const __FlashStringHelper* extra, const __FlashStringHelper* help = nullptr) {
  p += F("<label>");
  p += label;
  p += F("<input name=\"");
  p += field;
  p += F("\" maxlength=\"");
  p += maxLen;
  p += F("\" value=\"");
  p += htmlEscape(value);
  p += F("\" autocapitalize=\"off\" autocorrect=\"off\" spellcheck=\"false\" ");
  p += extra;
  p += F("></label>");
  if (help) {
    p += F("<span class=\"h\">");
    p += help;
    p += F("</span>");
  }
}

// Trocar a rede com o campo vazio apaga a senha salva (ver resolveSecret).
inline void addSecret(String& p, const __FlashStringHelper* label, const char* field, const char* clearField, bool saved,
                      const __FlashStringHelper* help) {
  p += F("<label>");
  p += label;
  p += F("<input type=\"password\" id=\"");
  p += field;
  p += F("\" name=\"");
  p += field;
  p += F("\" maxlength=\"63\" autocomplete=\"new-password\" placeholder=\"");
  p += saved ? F("senha salva") : F("sem senha salva");
  p += F("\"></label><span class=\"h\">");
  p += help;
  p += F("</span><label><input type=\"checkbox\" name=\"");
  p += clearField;
  p += F("\">Apagar a senha salva</label>");
}

inline void addLight(String& p, int number, tally::Mode current, uint8_t bright) {
  static const char* const NAMES[] = {"Vermelho no ar, verde no preview", "Verde sempre aceso, vermelho no ar",
                                      "Só vermelho (frente, sem avisos)", "Transmissão On Air (sem avisos)"};
  p += F("<label>Luz ");
  p += number;
  p += F("<select name=\"m");
  p += number;
  p += F("\">");
  for (int i = 1; i <= 4; ++i) {
    p += F("<option value=\"");
    p += i;
    p += '"';
    if (i == static_cast<int>(current)) p += F(" selected");
    p += '>';
    p += NAMES[i - 1];
    p += F("</option>");
  }
  p += F("</select></label><label>Brilho da luz ");
  p += number;
  p += F(": <output id=\"v");
  p += number;
  p += F("\">");
  p += bright;
  p += F("%</output><input type=\"range\" min=\"1\" max=\"100\" id=\"b");
  p += number;
  p += F("\" name=\"b");
  p += number;
  p += F("\" value=\"");
  p += bright;
  p += F("\" data-bri=\"v");
  p += number;
  p += F("\"></label>");
}

inline void addLightTest(String& p) {
  p += F("<details><summary>Testar as luzes</summary><span class=\"h\">Pisca uma luz para saber qual é qual.</span>");
  for (int number = 1; number <= 2; ++number) {
    p += F("<button type=\"button\" data-led=\"");
    p += number;
    p += F("\">Piscar a luz ");
    p += number;
    p += F("</button>");
  }
  p += F("</details>");
}

inline String buildBody(const Config& c, const char* mac, const String& networks) {
  String p;
  p.reserve(5800 + networks.length());
  p += F("<div id=\"card\"><b id=\"st\">...</b><span id=\"sub\"></span></div>"
         "<section id=\"ver\"><span id=\"vertext\">Versão " TALLY_VERSION "</span>"
         "<a id=\"verbtn\" class=\"btn\" target=\"_blank\" hidden>Atualizar pelo hub</a></section><p class=\"h\">");
  p += c.name[0] ? htmlEscape(c.name) : String(F("Tally"));
  p += F(" · câmera ");
  p += c.camera;
  p += F(" · ");
  p += mac;
  p += F("</p><form method=\"post\" action=\"/save\">");

  p += F("<section><h2>Este tally</h2>");
  addInput(p, F("Número da câmera"), "cam", String(c.camera).c_str(), 4, F("inputmode=\"numeric\""),
           F("O número desta câmera na mesa de corte."));
  addInput(p, F("Apelido (opcional)"), "name", c.name, 32, F(""));
  p += F("</section><section><h2>Wi-Fi</h2><span class=\"h\">Só redes de 2,4 GHz.</span>");
  addInput(p, F("Nome da rede"), "ssid", c.ssid, 32, F("id=\"ssid\""));
  if (networks.length() > 0) {
    p += F("<span class=\"h\">Toque para usar o nome exato:</span>");
    p += networks;
  }
  addSecret(p, F("Senha do Wi-Fi"), "pass", "clearpass", c.pass[0] != '\0',
            F("Em branco mantém a senha salva. Ao trocar de rede, digite a senha."));

  p += F("</section><section><h2>Luzes</h2><span class=\"h\">Na luz virada para quem aparece na câmera, use "
         "“Só vermelho”. Ao soltar o controle de brilho, as duas acendem em vermelho por 5 segundos para "
         "você comparar. Vale de verdade depois de salvar.</span>");
  addLight(p, 1, c.mode1, c.bright1);
  addLight(p, 2, c.mode2, c.bright2);

  p += F("</section>");
  addLightTest(p);
  p += F("<details><summary>Avançado</summary>");
  addInput(p, F("IP do hub (opcional)"), "hubip", c.hubIp, 15, F("inputmode=\"decimal\""),
           F("Deixe vazio: o tally acha o hub sozinho. O ATEM, vMix ou OBS é escolhido na página do hub."));
  p += F("<label><input type=\"checkbox\" name=\"lowtx\"");
  if (c.lowTx) p += F(" checked");
  p += F(">Wi-Fi com potência reduzida</label><span class=\"h\">Ajuda algumas placas ESP32-C3 SuperMini.</span>"
         "</details><button class=\"save\">Salvar e reiniciar</button></form>");
  return p;
}
