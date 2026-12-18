// workflow-record Desktop half: "Teach a task".
//
// Start recording one browser tab you pick, see that it is recording (and which tab) while
// you work, stop into a preview of everything the file will hold (passwords and site-marked
// code/card fields already hidden), hide any other value, URL or name yourself, then save. Handing the recording to your model is a separate,
// explained step: nothing is sent while you record, preview or discard.
//
// Talks only to this plugin's own backend (dashboard/plugin_api.py) through ctx.rest.
import {
  Badge,
  Button,
  COMPOSER_AREAS,
  Codicon,
  PALETTE_AREA,
  ROUTES_AREA,
  SIDEBAR_NAV_AREA,
  TITLEBAR_AREAS,
  atom,
  host,
  usePluginI18n,
  useValue
} from '@hermes/plugin-sdk'
import { useCallback, useEffect, useState } from 'react'
import { jsx, jsxs } from 'react/jsx-runtime'

const ID = 'workflow-record'
const PATH = '/workflow-record'
const POLL_MS = 2000

const en = {
  nav: 'Teach a task',
  paletteOpen: 'Teach Hermes a browser task',
  title: 'Teach Hermes a browser task',
  intro:
    'Do the task once in your browser while Hermes watches one tab. Password fields, and one-time-code or card-number fields the site marks as such, are hidden inside the page before Hermes sees them. Everything else you type is recorded as typed; you review it and can hide more before anything is saved.',
  pickTab: 'Choose the tab to record',
  pickTabHint: 'Only this tab is recorded. Anything you do in other tabs or windows is not.',
  refresh: 'Refresh tabs',
  noBrowser: 'No browser to record',
  noBrowserHint: x =>
    `Start Chrome with remote debugging (in a chat, /browser connect opens one on port 9222), or set browser.cdp_url. Details: ${x}`,
  noTabs: 'The browser has no open tabs. Open the page you want to teach, then refresh.',
  untitled: 'Untitled tab',
  start: 'Start recording',
  starting: 'Starting…',
  recordingLabel: 'Recording',
  recordingTab: 'Recording only this tab',
  stepsSoFar: n => (n === 1 ? '1 action captured so far' : `${n} actions captured so far`),
  recordingHint: 'Work in that tab as you normally would. Come back here and press Stop when you are done.',
  stop: 'Stop and review',
  discard: 'Discard',
  discardHint: 'Discarding deletes the recording. Nothing is saved and nothing is sent.',
  discarded: 'Recording discarded. Nothing was saved or sent.',
  recorderStopped: x => `The recorder stopped: ${x}`,
  previewTitle: 'Review what was recorded',
  previewHint:
    'Nothing has been saved or sent. Review every field below, including URLs and the file name. Use Hide on each copy of a sensitive value. For values of 1 or 2 characters, only the selected field is hidden.',
  noSteps: 'No actions were captured in that tab.',
  stepClick: 'Click',
  stepInput: 'Type',
  stepEnter: 'Press Enter',
  stepNavigate: 'Go to',
  stepManual: 'Step',
  hidden: 'Hidden',
  hide: 'Hide',
  startUrl: 'Starting page',
  startedAt: 'Recorded at',
  fileName: 'File name',
  fieldUrl: 'Page address',
  fieldSelector: 'Element',
  fieldText: 'Label',
  fieldValue: 'Typed',
  atSeconds: s => `at ${s} s`,
  save: 'Save recording',
  saving: 'Saving…',
  savedTitle: n => (n === 1 ? 'Saved 1 step' : `Saved ${n} steps`),
  savedAt: x => `Saved on this computer at ${x}. It has not been sent anywhere.`,
  transferTitle: 'Before you teach it',
  transferBody: x =>
    `Teaching sends this recording, with hidden values still hidden, to the model this chat uses (${x}) as a chat message. That model reads the steps and writes a skill that repeats them with the browser tools.`,
  transferUnknownModel: 'your active model',
  teach: 'Send to /learn',
  copy: 'Copy the /learn line',
  copied: 'Copied the /learn line',
  notNow: 'Not now',
  sending: 'Sending…',
  sendUnavailable:
    'This version of Hermes Desktop cannot hand the line to a chat, so nothing was sent. Copy the /learn line and paste it into a chat instead.',
  sendFailed:
    'No chat took the /learn line, so nothing was sent. The recording is still saved: copy the line and paste it into a chat.',
  sent: (a, m) => `Sent to /learn in a new chat for ${a} on ${m}`,
  sendUnconfirmed:
    'The line went to a new chat, but that chat was not seen taking it, so it may not have been sent. Check that chat before sending again; the recording is still saved.',
  sendWrongAgent:
    x => `The new chat did not open for ${x}, the agent that saved this recording, so nothing was sent. Copy the /learn line and paste it into a chat for ${x}.`,
  sendModelChanged:
    x => `The new chat runs ${x}, not the model named above, so nothing was sent. Check the model above, then press Send again.`,
  failed: x => `Something went wrong: ${x}`,
  updateRecorder: 'Update workflow-record on this agent before starting a recording.',
  replaced: 'That recording was discarded or replaced in another window, so nothing was done to it. This page now shows the current one.',
  elsewhere: "Another profile is recording in this browser. Switch to that profile to stop, discard or save it; its tab and steps are not shown here.",
  otherProfile: "That recording belongs to another profile, so nothing was done to it. Switch to that profile to stop, discard or save it.",
  backendOff:
    'The workflow-record plugin is not enabled for this agent. Enable it in Capabilities → Plugins (its agent half), then reopen this page.'
}

const LOCALES = {
  en,
  de: {
    nav: 'Aufgabe beibringen',
    paletteOpen: 'Hermes eine Browser-Aufgabe beibringen',
    title: 'Hermes eine Browser-Aufgabe beibringen',
    intro:
      'Erledige die Aufgabe einmal im Browser, während Hermes einen Tab beobachtet. Passwortfelder sowie Einmalcode- und Kartennummernfelder, die die Seite als solche kennzeichnet, werden schon in der Seite verborgen, bevor Hermes sie sieht. Alles andere wird so aufgezeichnet, wie du es tippst; du prüfst es und kannst vor dem Speichern weiteres verbergen.',
    pickTab: 'Tab zum Aufzeichnen wählen',
    pickTabHint: 'Nur dieser Tab wird aufgezeichnet. Was du in anderen Tabs oder Fenstern tust, nicht.',
    refresh: 'Tabs aktualisieren',
    noBrowser: 'Kein Browser zum Aufzeichnen',
    noBrowserHint: x =>
      `Starte Chrome mit Remote-Debugging (im Chat öffnet /browser connect einen auf Port 9222) oder setze browser.cdp_url. Details: ${x}`,
    noTabs: 'Der Browser hat keine offenen Tabs. Öffne die Seite, die du beibringen willst, und aktualisiere.',
    untitled: 'Tab ohne Titel',
    start: 'Aufzeichnung starten',
    starting: 'Wird gestartet…',
    recordingLabel: 'Aufnahme',
    recordingTab: 'Nur dieser Tab wird aufgezeichnet',
    stepsSoFar: n => (n === 1 ? 'Bisher 1 Aktion erfasst' : `Bisher ${n} Aktionen erfasst`),
    recordingHint: 'Arbeite in diesem Tab wie gewohnt. Komm hierher zurück und drücke Stopp, wenn du fertig bist.',
    stop: 'Stoppen und prüfen',
    discard: 'Verwerfen',
    discardHint: 'Verwerfen löscht die Aufzeichnung. Nichts wird gespeichert oder gesendet.',
    discarded: 'Aufzeichnung verworfen. Nichts wurde gespeichert oder gesendet.',
    recorderStopped: x => `Die Aufzeichnung wurde beendet: ${x}`,
    previewTitle: 'Aufgezeichnetes prüfen',
    previewHint:
      'Noch ist nichts gespeichert oder gesendet. Prüfe alle Felder, auch URLs und Dateinamen. Wähle bei jedem Vorkommen vertraulicher Daten „Verbergen“. Bei 1 oder 2 Zeichen wird nur das ausgewählte Feld verborgen.',
    noSteps: 'In diesem Tab wurden keine Aktionen erfasst.',
    stepClick: 'Klick',
    stepInput: 'Eingabe',
    stepEnter: 'Enter drücken',
    stepNavigate: 'Gehe zu',
    stepManual: 'Schritt',
    hidden: 'Verborgen',
    hide: 'Verbergen',
    startUrl: 'Startseite',
    startedAt: 'Aufgezeichnet am',
    fileName: 'Dateiname',
    fieldUrl: 'Seitenadresse',
    fieldSelector: 'Element',
    fieldText: 'Beschriftung',
    fieldValue: 'Getippt',
    atSeconds: s => `bei ${s} s`,
    save: 'Aufzeichnung speichern',
    saving: 'Wird gespeichert…',
    savedTitle: n => (n === 1 ? '1 Schritt gespeichert' : `${n} Schritte gespeichert`),
    savedAt: x => `Auf diesem Computer gespeichert unter ${x}. Sie wurde nirgendwohin gesendet.`,
    transferTitle: 'Bevor du es beibringst',
    transferBody: x =>
      `Beim Beibringen wird diese Aufzeichnung (verborgene Werte bleiben verborgen) als Chatnachricht an das Modell dieses Chats (${x}) gesendet. Dieses Modell liest die Schritte und schreibt einen Skill, der sie mit den Browser-Tools wiederholt.`,
    transferUnknownModel: 'dein aktives Modell',
    teach: 'An /learn senden',
    copy: '/learn-Zeile kopieren',
    copied: '/learn-Zeile kopiert',
    notNow: 'Nicht jetzt',
    sending: 'Wird gesendet…',
    sendUnavailable:
      'Diese Version von Hermes Desktop kann die Zeile nicht an einen Chat übergeben, daher wurde nichts gesendet. Kopiere die /learn-Zeile und füge sie in einen Chat ein.',
    sendFailed:
      'Kein Chat hat die /learn-Zeile angenommen, daher wurde nichts gesendet. Die Aufzeichnung bleibt gespeichert: Kopiere die Zeile und füge sie in einen Chat ein.',
    sent: (a, m) => `An /learn in einem neuen Chat für ${a} mit ${m} gesendet`,
    sendUnconfirmed:
      'Die Zeile ging an einen neuen Chat, aber es war nicht zu sehen, dass er sie angenommen hat; sie wurde also vielleicht nicht gesendet. Prüfe diesen Chat, bevor du erneut sendest. Die Aufnahme bleibt gespeichert.',
    sendWrongAgent:
      x => `Der neue Chat wurde nicht für ${x} geöffnet, den Agenten, der diese Aufnahme gespeichert hat, daher wurde nichts gesendet. Kopiere die /learn-Zeile und füge sie in einen Chat von ${x} ein.`,
    sendModelChanged:
      x => `Der neue Chat nutzt ${x}, nicht das oben genannte Modell, daher wurde nichts gesendet. Prüfe das Modell oben und sende dann erneut.`,
    failed: x => `Etwas ist schiefgelaufen: ${x}`,
    updateRecorder: 'Aktualisiere workflow-record auf diesem Agenten vor der Aufnahme.',
    replaced: 'Diese Aufzeichnung wurde in einem anderen Fenster verworfen oder ersetzt, daher wurde nichts damit gemacht. Diese Seite zeigt jetzt die aktuelle.',
    elsewhere: "Ein anderes Profil nimmt gerade in diesem Browser auf. Wechsle zu diesem Profil, um die Aufnahme zu beenden, zu verwerfen oder zu speichern; ihr Tab und ihre Schritte werden hier nicht angezeigt.",
    otherProfile: "Diese Aufnahme gehört zu einem anderen Profil, daher wurde nichts damit gemacht. Wechsle zu diesem Profil, um sie zu beenden, zu verwerfen oder zu speichern.",
    backendOff:
      'Das Plugin workflow-record ist für diesen Agenten nicht aktiviert. Aktiviere es unter Fähigkeiten → Plugins (Agententeil) und öffne diese Seite erneut.'
  },
  es: {
    nav: 'Enseñar una tarea',
    paletteOpen: 'Enseñar a Hermes una tarea del navegador',
    title: 'Enseñar a Hermes una tarea del navegador',
    intro:
      'Haz la tarea una vez en tu navegador mientras Hermes observa una pestaña. Los campos de contraseña, y los de código de un solo uso o número de tarjeta que el sitio marca como tales, se ocultan dentro de la página antes de que Hermes los vea. Todo lo demás se graba tal como lo escribes; lo revisas y puedes ocultar más antes de guardar.',
    pickTab: 'Elige la pestaña que se grabará',
    pickTabHint: 'Solo se graba esta pestaña. Lo que hagas en otras pestañas o ventanas, no.',
    refresh: 'Actualizar pestañas',
    noBrowser: 'No hay navegador que grabar',
    noBrowserHint: x =>
      `Inicia Chrome con depuración remota (en un chat, /browser connect abre uno en el puerto 9222) o define browser.cdp_url. Detalles: ${x}`,
    noTabs: 'El navegador no tiene pestañas abiertas. Abre la página que quieres enseñar y actualiza.',
    untitled: 'Pestaña sin título',
    start: 'Empezar a grabar',
    starting: 'Iniciando…',
    recordingLabel: 'Grabando',
    recordingTab: 'Solo se graba esta pestaña',
    stepsSoFar: n => (n === 1 ? '1 acción capturada hasta ahora' : `${n} acciones capturadas hasta ahora`),
    recordingHint: 'Trabaja en esa pestaña como siempre. Vuelve aquí y pulsa Detener cuando termines.',
    stop: 'Detener y revisar',
    discard: 'Descartar',
    discardHint: 'Descartar elimina la grabación. No se guarda ni se envía nada.',
    discarded: 'Grabación descartada. No se guardó ni se envió nada.',
    recorderStopped: x => `La grabación se detuvo: ${x}`,
    previewTitle: 'Revisa lo que se grabó',
    previewHint:
      'Aún no se ha guardado ni enviado nada. Revisa todos los campos, incluidas las URL y el nombre del archivo. Marca «Ocultar» en cada aparición de un dato sensible. Si tiene 1 o 2 caracteres, solo se oculta el campo seleccionado.',
    noSteps: 'No se capturó ninguna acción en esa pestaña.',
    stepClick: 'Clic',
    stepInput: 'Escribir',
    stepEnter: 'Pulsar Intro',
    stepNavigate: 'Ir a',
    stepManual: 'Paso',
    hidden: 'Oculto',
    hide: 'Ocultar',
    startUrl: 'Página inicial',
    startedAt: 'Grabado el',
    fileName: 'Nombre del archivo',
    fieldUrl: 'Dirección de la página',
    fieldSelector: 'Elemento',
    fieldText: 'Etiqueta',
    fieldValue: 'Escrito',
    atSeconds: s => `a los ${s} s`,
    save: 'Guardar grabación',
    saving: 'Guardando…',
    savedTitle: n => (n === 1 ? '1 paso guardado' : `${n} pasos guardados`),
    savedAt: x => `Guardada en este equipo en ${x}. No se ha enviado a ningún sitio.`,
    transferTitle: 'Antes de enseñarla',
    transferBody: x =>
      `Al enseñarla, esta grabación (con los valores ocultos aún ocultos) se envía como mensaje de chat al modelo que usa este chat (${x}). Ese modelo lee los pasos y escribe una habilidad que los repite con las herramientas del navegador.`,
    transferUnknownModel: 'tu modelo activo',
    teach: 'Enviar a /learn',
    copy: 'Copiar la línea /learn',
    copied: 'Línea /learn copiada',
    notNow: 'Ahora no',
    sending: 'Enviando…',
    sendUnavailable:
      'Esta versión de Hermes Desktop no puede pasar la línea a un chat, así que no se envió nada. Copia la línea /learn y pégala en un chat.',
    sendFailed:
      'Ningún chat aceptó la línea /learn, así que no se envió nada. La grabación sigue guardada: copia la línea y pégala en un chat.',
    sent: (a, m) => `Enviada a /learn en un chat nuevo de ${a} con ${m}`,
    sendUnconfirmed:
      'La línea fue a un chat nuevo, pero no se vio que ese chat la aceptara, así que puede que no se haya enviado. Revisa ese chat antes de volver a enviarla; la grabación sigue guardada.',
    sendWrongAgent:
      x => `El chat nuevo no se abrió para ${x}, el agente que guardó esta grabación, así que no se envió nada. Copia la línea /learn y pégala en un chat de ${x}.`,
    sendModelChanged:
      x => `El chat nuevo usa ${x}, no el modelo indicado arriba, así que no se envió nada. Revisa el modelo de arriba y vuelve a pulsar Enviar.`,
    failed: x => `Algo salió mal: ${x}`,
    updateRecorder: 'Actualiza workflow-record en este agente antes de grabar.',
    replaced: 'Esa grabación se descartó o se reemplazó en otra ventana, así que no se hizo nada con ella. Esta página muestra ahora la actual.',
    elsewhere: "Otro perfil está grabando en este navegador. Cambia a ese perfil para detener, descartar o guardar la grabación; su pestaña y sus pasos no se muestran aquí.",
    otherProfile: "Esa grabación pertenece a otro perfil, así que no se hizo nada con ella. Cambia a ese perfil para detenerla, descartarla o guardarla.",
    backendOff:
      'El plugin workflow-record no está activado para este agente. Actívalo en Capacidades → Plugins (su parte de agente) y vuelve a abrir esta página.'
  },
  fr: {
    nav: 'Enseigner une tâche',
    paletteOpen: 'Apprendre à Hermes une tâche du navigateur',
    title: 'Apprendre à Hermes une tâche du navigateur',
    intro:
      "Faites la tâche une fois dans votre navigateur pendant que Hermes observe un onglet. Les champs de mot de passe, ainsi que les champs de code à usage unique ou de numéro de carte que le site signale comme tels, sont masqués dans la page avant que Hermes ne les voie. Tout le reste est enregistré tel que saisi ; vous le vérifiez et pouvez masquer davantage avant l'enregistrement.",
    pickTab: "Choisissez l'onglet à enregistrer",
    pickTabHint: "Seul cet onglet est enregistré. Ce que vous faites dans d'autres onglets ou fenêtres ne l'est pas.",
    refresh: 'Actualiser les onglets',
    noBrowser: 'Aucun navigateur à enregistrer',
    noBrowserHint: x =>
      `Lancez Chrome avec le débogage à distance (dans une conversation, /browser connect en ouvre un sur le port 9222) ou définissez browser.cdp_url. Détails : ${x}`,
    noTabs: "Le navigateur n'a aucun onglet ouvert. Ouvrez la page à enseigner, puis actualisez.",
    untitled: 'Onglet sans titre',
    start: "Démarrer l'enregistrement",
    starting: 'Démarrage…',
    recordingLabel: 'Enregistrement',
    recordingTab: 'Seul cet onglet est enregistré',
    stepsSoFar: n => (n === 1 ? '1 action capturée pour le moment' : `${n} actions capturées pour le moment`),
    recordingHint: "Travaillez dans cet onglet comme d'habitude. Revenez ici et appuyez sur Arrêter quand vous avez fini.",
    stop: 'Arrêter et vérifier',
    discard: 'Abandonner',
    discardHint: "Abandonner supprime l'enregistrement. Rien n'est sauvegardé ni envoyé.",
    discarded: "Enregistrement abandonné. Rien n'a été sauvegardé ni envoyé.",
    recorderStopped: x => `L'enregistrement s'est arrêté : ${x}`,
    previewTitle: 'Vérifiez ce qui a été enregistré',
    previewHint:
      'Rien n’a été enregistré ni envoyé. Vérifiez tous les champs, y compris les URL et le nom du fichier. Cochez « Masquer » pour chaque occurrence d’une donnée sensible. Pour 1 ou 2 caractères, seul le champ sélectionné est masqué.',
    noSteps: "Aucune action n'a été capturée dans cet onglet.",
    stepClick: 'Clic',
    stepInput: 'Saisie',
    stepEnter: 'Appuyer sur Entrée',
    stepNavigate: 'Aller à',
    stepManual: 'Étape',
    hidden: 'Masqué',
    hide: 'Masquer',
    startUrl: 'Page de départ',
    startedAt: 'Enregistré le',
    fileName: 'Nom du fichier',
    fieldUrl: 'Adresse de la page',
    fieldSelector: 'Élément',
    fieldText: 'Libellé',
    fieldValue: 'Saisi',
    atSeconds: s => `à ${s} s`,
    save: "Sauvegarder l'enregistrement",
    saving: 'Sauvegarde…',
    savedTitle: n => (n === 1 ? '1 étape sauvegardée' : `${n} étapes sauvegardées`),
    savedAt: x => `Sauvegardé sur cet ordinateur dans ${x}. Il n'a été envoyé nulle part.`,
    transferTitle: "Avant de l'enseigner",
    transferBody: x =>
      `L'enseigner envoie cet enregistrement (les valeurs masquées restent masquées) comme message de conversation au modèle de cette conversation (${x}). Ce modèle lit les étapes et écrit une compétence qui les répète avec les outils du navigateur.`,
    transferUnknownModel: 'votre modèle actif',
    teach: 'Envoyer à /learn',
    copy: 'Copier la ligne /learn',
    copied: 'Ligne /learn copiée',
    notNow: 'Pas maintenant',
    sending: 'Envoi…',
    sendUnavailable:
      'Cette version de Hermes Desktop ne peut pas transmettre la ligne à une conversation, donc rien n\'a été envoyé. Copiez la ligne /learn et collez-la dans une conversation.',
    sendFailed:
      'Aucune conversation n\'a reçu la ligne /learn, donc rien n\'a été envoyé. L\'enregistrement reste sauvegardé : copiez la ligne et collez-la dans une conversation.',
    sent: (a, m) => `Envoyé à /learn dans une nouvelle conversation de ${a} avec ${m}`,
    sendUnconfirmed:
      'La ligne est partie vers une nouvelle conversation, mais celle-ci n’a pas été vue la prendre en charge : elle n’a peut-être pas été envoyée. Vérifiez cette conversation avant de renvoyer ; l’enregistrement reste sauvegardé.',
    sendWrongAgent:
      x => `La nouvelle conversation ne s’est pas ouverte pour ${x}, l’agent qui a enregistré ceci, donc rien n’a été envoyé. Copiez la ligne /learn et collez-la dans une conversation de ${x}.`,
    sendModelChanged:
      x => `La nouvelle conversation utilise ${x}, pas le modèle indiqué ci-dessus, donc rien n’a été envoyé. Vérifiez le modèle ci-dessus, puis renvoyez.`,
    failed: x => `Une erreur s'est produite : ${x}`,
    updateRecorder: 'Mettez à jour workflow-record sur cet agent avant de commencer un enregistrement.',
    replaced: "Cet enregistrement a été abandonné ou remplacé dans une autre fenêtre, donc rien n'a été fait. Cette page affiche maintenant l'enregistrement actuel.",
    elsewhere: "Un autre profil enregistre dans ce navigateur. Passez à ce profil pour arrêter, abandonner ou enregistrer l'enregistrement ; son onglet et ses étapes ne sont pas affichés ici.",
    otherProfile: "Cet enregistrement appartient à un autre profil, donc rien n'a été fait. Passez à ce profil pour l'arrêter, l'abandonner ou l'enregistrer.",
    backendOff:
      "Le plugin workflow-record n'est pas activé pour cet agent. Activez-le dans Capacités → Plugins (sa partie agent), puis rouvrez cette page."
  },
  ja: {
    nav: 'タスクを教える',
    paletteOpen: 'Hermes にブラウザー作業を教える',
    title: 'Hermes にブラウザー作業を教える',
    intro:
      'Hermes が 1 つのタブを見ている間に、ブラウザーで作業を一度だけ行ってください。パスワード欄と、サイトがワンタイムコード欄・カード番号欄として示している欄は、Hermes に届く前にページ内で隠されます。それ以外の入力は入力どおりに記録されます。保存前に確認して、さらに隠すことができます。',
    pickTab: '記録するタブを選択',
    pickTabHint: '記録されるのはこのタブだけです。ほかのタブやウィンドウでの操作は記録されません。',
    refresh: 'タブを更新',
    noBrowser: '記録できるブラウザーがありません',
    noBrowserHint: x =>
      `リモートデバッグを有効にして Chrome を起動するか(チャットで /browser connect を使うとポート 9222 で起動します)、browser.cdp_url を設定してください。詳細: ${x}`,
    noTabs: 'ブラウザーに開いているタブがありません。教えたいページを開いてから更新してください。',
    untitled: '無題のタブ',
    start: '記録を開始',
    starting: '開始しています…',
    recordingLabel: '記録中',
    recordingTab: 'このタブだけを記録中',
    stepsSoFar: n => `これまでに ${n} 件の操作を記録`,
    recordingHint: 'そのタブでいつもどおり作業してください。終わったらここに戻って停止を押してください。',
    stop: '停止して確認',
    discard: '破棄',
    discardHint: '破棄すると記録は削除されます。何も保存も送信もされません。',
    discarded: '記録を破棄しました。何も保存も送信もされていません。',
    recorderStopped: x => `記録が停止しました: ${x}`,
    previewTitle: '記録内容を確認',
    previewHint:
      'まだ保存も送信もされていません。URL とファイル名を含む全項目を確認し、機密情報がある箇所ごとに「隠す」を選んでください。1～2 文字の値は選んだ項目でのみ隠れます。',
    noSteps: 'そのタブでは操作が記録されませんでした。',
    stepClick: 'クリック',
    stepInput: '入力',
    stepEnter: 'Enter を押す',
    stepNavigate: '移動',
    stepManual: '手順',
    hidden: '非表示',
    hide: '隠す',
    startUrl: '開始ページ',
    startedAt: '記録日時',
    fileName: 'ファイル名',
    fieldUrl: 'ページアドレス',
    fieldSelector: '要素',
    fieldText: 'ラベル',
    fieldValue: '入力',
    atSeconds: s => `${s} 秒`,
    save: '記録を保存',
    saving: '保存しています…',
    savedTitle: n => `${n} 件の手順を保存しました`,
    savedAt: x => `このコンピューターの ${x} に保存しました。どこにも送信されていません。`,
    transferTitle: '教える前に',
    transferBody: x =>
      `教えると、この記録(隠した値は隠したまま)がチャットメッセージとして、このチャットのモデル(${x})に送信されます。そのモデルが手順を読み、ブラウザーツールで繰り返すスキルを作成します。`,
    transferUnknownModel: '現在のモデル',
    teach: '/learn に送信',
    copy: '/learn の行をコピー',
    copied: '/learn の行をコピーしました',
    notNow: '今はしない',
    sending: '送信中…',
    sendUnavailable:
      'このバージョンの Hermes Desktop は行をチャットに渡せないため、何も送信されていません。/learn の行をコピーしてチャットに貼り付けてください。',
    sendFailed:
      '/learn の行を受け取ったチャットがないため、何も送信されていません。記録は保存されたままです。行をコピーしてチャットに貼り付けてください。',
    sent: (a, m) => `${a} の新しいチャット（${m}）の /learn に送信しました`,
    sendUnconfirmed:
      '行は新しいチャットに渡されましたが、そのチャットが受け付けたことを確認できず、送信されていない可能性があります。もう一度送る前にそのチャットを確認してください。録画は保存されたままです。',
    sendWrongAgent:
      x => `新しいチャットがこの録画を保存したエージェント ${x} で開かなかったため、何も送信していません。/learn の行をコピーして ${x} のチャットに貼り付けてください。`,
    sendModelChanged:
      x => `新しいチャットは上に表示したモデルではなく ${x} を使っているため、何も送信していません。上のモデルを確認してから、もう一度送信してください。`,
    failed: x => `問題が発生しました: ${x}`,
    updateRecorder: '録画を開始する前に、このエージェントの workflow-record を更新してください。',
    replaced: 'その記録は別のウィンドウで破棄または置き換えられたため、何も行われませんでした。このページには現在の記録が表示されています。',
    elsewhere: "別のプロファイルがこのブラウザで記録中です。停止・破棄・保存するにはそのプロファイルに切り替えてください。そのタブと手順はここには表示されません。",
    otherProfile: "その記録は別のプロファイルのものなので、何も行われませんでした。停止・破棄・保存するにはそのプロファイルに切り替えてください。",
    backendOff:
      'このエージェントでは workflow-record プラグインが有効になっていません。機能 → プラグイン(エージェント側)で有効にしてから、このページを開き直してください。'
  },
  zh: {
    nav: '教一个任务',
    paletteOpen: '教 Hermes 一个浏览器任务',
    title: '教 Hermes 一个浏览器任务',
    intro: '在 Hermes 观察一个标签页时,在浏览器中完成一次任务。密码字段,以及网站标明为一次性验证码或卡号的字段,会在 Hermes 看到之前就在页面内隐藏。其他输入会按原样录制;保存前你可以检查并隐藏更多内容。',
    pickTab: '选择要录制的标签页',
    pickTabHint: '只录制这个标签页。你在其他标签页或窗口中的操作不会被录制。',
    refresh: '刷新标签页',
    noBrowser: '没有可录制的浏览器',
    noBrowserHint: x =>
      `请以远程调试模式启动 Chrome(在对话中,/browser connect 会在 9222 端口打开一个),或设置 browser.cdp_url。详情:${x}`,
    noTabs: '浏览器没有打开的标签页。打开你要教的页面,然后刷新。',
    untitled: '无标题标签页',
    start: '开始录制',
    starting: '正在开始…',
    recordingLabel: '录制中',
    recordingTab: '只录制这个标签页',
    stepsSoFar: n => `目前已捕获 ${n} 个操作`,
    recordingHint: '像平常一样在那个标签页中操作。完成后回到这里按“停止”。',
    stop: '停止并检查',
    discard: '丢弃',
    discardHint: '丢弃会删除这次录制。不会保存,也不会发送任何内容。',
    discarded: '已丢弃录制。没有保存或发送任何内容。',
    recorderStopped: x => `录制已停止:${x}`,
    previewTitle: '检查录制的内容',
    previewHint: '尚未保存或发送。请检查所有字段，包括网址和文件名。敏感信息每出现一次，都请勾选“隐藏”。只有 1 或 2 个字符的值仅在所选字段中隐藏。',
    noSteps: '那个标签页中没有捕获到操作。',
    stepClick: '点击',
    stepInput: '输入',
    stepEnter: '按 Enter',
    stepNavigate: '前往',
    stepManual: '步骤',
    hidden: '已隐藏',
    hide: '隐藏',
    startUrl: '起始页面',
    startedAt: '录制时间',
    fileName: '文件名',
    fieldUrl: '页面地址',
    fieldSelector: '元素',
    fieldText: '标签',
    fieldValue: '输入内容',
    atSeconds: s => `第 ${s} 秒`,
    save: '保存录制',
    saving: '正在保存…',
    savedTitle: n => `已保存 ${n} 个步骤`,
    savedAt: x => `已保存在这台电脑的 ${x}。尚未发送到任何地方。`,
    transferTitle: '在教之前',
    transferBody: x =>
      `教的时候,这份录制(已隐藏的值仍然隐藏)会作为一条对话消息发送给此对话使用的模型(${x})。该模型读取这些步骤,并编写一个用浏览器工具重复它们的技能。`,
    transferUnknownModel: '你当前的模型',
    teach: '发送到 /learn',
    copy: '复制 /learn 行',
    copied: '已复制 /learn 行',
    notNow: '暂不',
    sending: '正在发送…',
    sendUnavailable:
      '此版本的 Hermes Desktop 无法把这一行交给对话,因此没有发送任何内容。请复制 /learn 行并粘贴到对话中。',
    sendFailed:
      '没有对话接收这条 /learn 行,因此没有发送任何内容。录制仍已保存:请复制这一行并粘贴到对话中。',
    sent: (a, m) => `已发送到 ${a} 的新对话（${m}）中的 /learn`,
    sendUnconfirmed:
      '这一行已交给新对话，但没有看到该对话接收它，所以可能没有发送。再次发送前请先查看该对话；录制仍已保存。',
    sendWrongAgent:
      x => `新对话没有为保存此录制的智能体 ${x} 打开，因此没有发送任何内容。请复制 /learn 这一行并粘贴到 ${x} 的对话中。`,
    sendModelChanged:
      x => `新对话使用的是 ${x}，不是上面写明的模型，因此没有发送任何内容。请确认上面的模型后再次发送。`,
    failed: x => `出了点问题:${x}`,
    updateRecorder: '请先更新此智能体上的 workflow-record，再开始录制。',
    replaced: '该录制已在另一个窗口中被丢弃或替换,因此没有对它执行任何操作。此页面现在显示当前的录制。',
    elsewhere: "另一个配置文件正在此浏览器中录制。请切换到该配置文件以停止、丢弃或保存录制;此处不会显示它的标签页和步骤。",
    otherProfile: "该录制属于另一个配置文件,因此没有对它执行任何操作。请切换到该配置文件以停止、丢弃或保存它。",
    backendOff: '此智能体未启用 workflow-record 插件。请在“能力 → 插件”中启用它(智能体部分),然后重新打开此页面。'
  },
  'zh-hant': {
    nav: '教一個任務',
    paletteOpen: '教 Hermes 一個瀏覽器任務',
    title: '教 Hermes 一個瀏覽器任務',
    intro: '在 Hermes 觀察一個分頁時,在瀏覽器中完成一次任務。密碼欄位,以及網站標明為一次性驗證碼或卡號的欄位,會在 Hermes 看到之前就在頁面內隱藏。其他輸入會照原樣錄製;儲存前你可以檢查並隱藏更多內容。',
    pickTab: '選擇要錄製的分頁',
    pickTabHint: '只錄製這個分頁。你在其他分頁或視窗中的操作不會被錄製。',
    refresh: '重新整理分頁',
    noBrowser: '沒有可錄製的瀏覽器',
    noBrowserHint: x =>
      `請以遠端偵錯模式啟動 Chrome(在對話中,/browser connect 會在 9222 連接埠開啟一個),或設定 browser.cdp_url。詳情:${x}`,
    noTabs: '瀏覽器沒有開啟的分頁。開啟你要教的頁面,然後重新整理。',
    untitled: '無標題分頁',
    start: '開始錄製',
    starting: '正在開始…',
    recordingLabel: '錄製中',
    recordingTab: '只錄製這個分頁',
    stepsSoFar: n => `目前已擷取 ${n} 個操作`,
    recordingHint: '像平常一樣在那個分頁中操作。完成後回到這裡按「停止」。',
    stop: '停止並檢查',
    discard: '捨棄',
    discardHint: '捨棄會刪除這次錄製。不會儲存,也不會傳送任何內容。',
    discarded: '已捨棄錄製。沒有儲存或傳送任何內容。',
    recorderStopped: x => `錄製已停止:${x}`,
    previewTitle: '檢查錄製的內容',
    previewHint: '尚未儲存或傳送。請檢查所有欄位，包括網址和檔名。敏感資訊每出現一次，都請勾選「隱藏」。只有 1 或 2 個字元的值僅在所選欄位中隱藏。',
    noSteps: '那個分頁中沒有擷取到操作。',
    stepClick: '點擊',
    stepInput: '輸入',
    stepEnter: '按 Enter',
    stepNavigate: '前往',
    stepManual: '步驟',
    hidden: '已隱藏',
    hide: '隱藏',
    startUrl: '起始頁面',
    startedAt: '錄製時間',
    fileName: '檔案名稱',
    fieldUrl: '頁面網址',
    fieldSelector: '元素',
    fieldText: '標籤',
    fieldValue: '輸入內容',
    atSeconds: s => `第 ${s} 秒`,
    save: '儲存錄製',
    saving: '正在儲存…',
    savedTitle: n => `已儲存 ${n} 個步驟`,
    savedAt: x => `已儲存在這台電腦的 ${x}。尚未傳送到任何地方。`,
    transferTitle: '在教之前',
    transferBody: x =>
      `教的時候,這份錄製(已隱藏的值仍然隱藏)會作為一則對話訊息傳送給此對話使用的模型(${x})。該模型讀取這些步驟,並撰寫一個用瀏覽器工具重複它們的技能。`,
    transferUnknownModel: '你目前的模型',
    teach: '傳送到 /learn',
    copy: '複製 /learn 行',
    copied: '已複製 /learn 行',
    notNow: '暫不',
    sending: '正在傳送…',
    sendUnavailable:
      '此版本的 Hermes Desktop 無法把這一行交給對話,因此沒有傳送任何內容。請複製 /learn 行並貼到對話中。',
    sendFailed:
      '沒有對話接收這條 /learn 行,因此沒有傳送任何內容。錄製仍已儲存:請複製這一行並貼到對話中。',
    sent: (a, m) => `已傳送到 ${a} 的新對話（${m}）中的 /learn`,
    sendUnconfirmed:
      '這一行已交給新對話，但沒有看到該對話接收它，所以可能沒有傳送。再次傳送前請先查看該對話；錄製仍已儲存。',
    sendWrongAgent:
      x => `新對話沒有為儲存此錄製的代理 ${x} 開啟，因此沒有傳送任何內容。請複製 /learn 這一行並貼到 ${x} 的對話中。`,
    sendModelChanged:
      x => `新對話使用的是 ${x}，不是上面寫明的模型，因此沒有傳送任何內容。請確認上面的模型後再次傳送。`,
    failed: x => `出了點問題:${x}`,
    updateRecorder: '請先更新此代理程式上的 workflow-record，再開始錄製。',
    replaced: '該錄製已在另一個視窗中被捨棄或取代,因此沒有對它執行任何操作。此頁面現在顯示目前的錄製。',
    elsewhere: "另一個設定檔正在此瀏覽器中錄製。請切換到該設定檔以停止、捨棄或儲存錄製;此處不會顯示它的分頁和步驟。",
    otherProfile: "該錄製屬於另一個設定檔,因此沒有對它執行任何操作。請切換到該設定檔以停止、捨棄或儲存它。",
    backendOff: '此代理程式未啟用 workflow-record 外掛。請在「功能 → 外掛」中啟用它(代理程式部分),然後重新開啟此頁面。'
  },
  ru: {
    nav: 'Научить задаче',
    paletteOpen: 'Научить Hermes задаче в браузере',
    title: 'Научить Hermes задаче в браузере',
    intro:
      'Выполните задачу один раз в браузере, пока Hermes наблюдает за одной вкладкой. Поля паролей, а также поля одноразовых кодов и номеров карт, которые сайт так помечает, скрываются прямо на странице, до того как их увидит Hermes. Всё остальное записывается как введено; вы проверите запись и сможете скрыть больше перед сохранением.',
    pickTab: 'Выберите вкладку для записи',
    pickTabHint: 'Записывается только эта вкладка. Действия в других вкладках и окнах не записываются.',
    refresh: 'Обновить вкладки',
    noBrowser: 'Нет браузера для записи',
    noBrowserHint: x =>
      `Запустите Chrome с удалённой отладкой (в чате /browser connect откроет его на порту 9222) или задайте browser.cdp_url. Подробности: ${x}`,
    noTabs: 'В браузере нет открытых вкладок. Откройте страницу, которой хотите научить, и обновите.',
    untitled: 'Вкладка без названия',
    start: 'Начать запись',
    starting: 'Запуск…',
    recordingLabel: 'Запись',
    recordingTab: 'Записывается только эта вкладка',
    stepsSoFar: n => `Записано действий: ${n}`,
    recordingHint: 'Работайте в этой вкладке как обычно. Когда закончите, вернитесь сюда и нажмите «Остановить».',
    stop: 'Остановить и проверить',
    discard: 'Удалить',
    discardHint: 'Удаление стирает запись. Ничего не сохраняется и не отправляется.',
    discarded: 'Запись удалена. Ничего не сохранено и не отправлено.',
    recorderStopped: x => `Запись остановилась: ${x}`,
    previewTitle: 'Проверьте, что записано',
    previewHint:
      'Ничего не сохранено и не отправлено. Проверьте все поля, включая адреса страниц и имя файла. Выберите «Скрыть» для каждого вхождения личных данных. Значения из 1 или 2 символов скрываются только в выбранном поле.',
    noSteps: 'В этой вкладке не записано ни одного действия.',
    stepClick: 'Нажатие',
    stepInput: 'Ввод',
    stepEnter: 'Нажать Enter',
    stepNavigate: 'Перейти',
    stepManual: 'Шаг',
    hidden: 'Скрыто',
    hide: 'Скрыть',
    startUrl: 'Начальная страница',
    startedAt: 'Записано',
    fileName: 'Имя файла',
    fieldUrl: 'Адрес страницы',
    fieldSelector: 'Элемент',
    fieldText: 'Надпись',
    fieldValue: 'Введено',
    atSeconds: s => `на ${s} с`,
    save: 'Сохранить запись',
    saving: 'Сохранение…',
    savedTitle: n => `Сохранено шагов: ${n}`,
    savedAt: x => `Сохранено на этом компьютере: ${x}. Никуда не отправлено.`,
    transferTitle: 'Прежде чем обучить',
    transferBody: x =>
      `При обучении эта запись (скрытые значения остаются скрытыми) отправляется сообщением в чат модели этого чата (${x}). Эта модель читает шаги и пишет навык, который повторяет их с помощью инструментов браузера.`,
    transferUnknownModel: 'ваша текущая модель',
    teach: 'Отправить в /learn',
    copy: 'Скопировать строку /learn',
    copied: 'Строка /learn скопирована',
    notNow: 'Не сейчас',
    sending: 'Отправка…',
    sendUnavailable:
      'Эта версия Hermes Desktop не может передать строку в чат, поэтому ничего не отправлено. Скопируйте строку /learn и вставьте её в чат.',
    sendFailed:
      'Ни один чат не принял строку /learn, поэтому ничего не отправлено. Запись сохранена: скопируйте строку и вставьте её в чат.',
    sent: (a, m) => `Отправлено в /learn в новом чате ${a} на ${m}`,
    sendUnconfirmed:
      'Строка ушла в новый чат, но не видно, что чат её принял, поэтому она могла не отправиться. Проверьте этот чат, прежде чем отправлять снова; запись сохранена.',
    sendWrongAgent:
      x => `Новый чат открылся не для ${x}, агента, который сохранил эту запись, поэтому ничего не отправлено. Скопируйте строку /learn и вставьте её в чат ${x}.`,
    sendModelChanged:
      x => `Новый чат использует ${x}, а не модель, указанную выше, поэтому ничего не отправлено. Проверьте модель выше и отправьте снова.`,
    failed: x => `Что-то пошло не так: ${x}`,
    updateRecorder: 'Перед записью обновите workflow-record у этого агента.',
    replaced: 'Эта запись была удалена или заменена в другом окне, поэтому с ней ничего не сделано. Теперь на странице показана текущая.',
    elsewhere: "В этом браузере идёт запись другого профиля. Переключитесь на этот профиль, чтобы остановить, удалить или сохранить запись; её вкладка и шаги здесь не показаны.",
    otherProfile: "Эта запись принадлежит другому профилю, поэтому с ней ничего не сделано. Переключитесь на этот профиль, чтобы остановить, удалить или сохранить её.",
    backendOff:
      'Плагин workflow-record не включён для этого агента. Включите его в «Возможности → Плагины» (часть агента) и откройте эту страницу снова.'
  },
  ar: {
    nav: 'علّم مهمة',
    paletteOpen: 'علّم Hermes مهمة في المتصفح',
    title: 'علّم Hermes مهمة في المتصفح',
    intro:
      'نفّذ المهمة مرة واحدة في متصفحك بينما يراقب Hermes علامة تبويب واحدة. تُخفى حقول كلمات المرور، وحقول الرموز لمرة واحدة وأرقام البطاقات التي يعلّمها الموقع بذلك، داخل الصفحة قبل أن يراها Hermes. يُسجَّل كل ما عدا ذلك كما كتبته؛ تراجعه ويمكنك إخفاء المزيد قبل الحفظ.',
    pickTab: 'اختر علامة التبويب التي ستُسجَّل',
    pickTabHint: 'تُسجَّل علامة التبويب هذه فقط. لا يُسجَّل ما تفعله في علامات تبويب أو نوافذ أخرى.',
    refresh: 'تحديث علامات التبويب',
    noBrowser: 'لا يوجد متصفح للتسجيل',
    noBrowserHint: x =>
      `شغّل Chrome مع التصحيح عن بُعد (في محادثة، يفتح /browser connect واحدًا على المنفذ 9222)، أو اضبط browser.cdp_url. التفاصيل: ${x}`,
    noTabs: 'لا توجد علامات تبويب مفتوحة في المتصفح. افتح الصفحة التي تريد تعليمها ثم حدّث.',
    untitled: 'علامة تبويب بلا عنوان',
    start: 'بدء التسجيل',
    starting: 'جارٍ البدء…',
    recordingLabel: 'يُسجِّل',
    recordingTab: 'تُسجَّل علامة التبويب هذه فقط',
    stepsSoFar: n => `عدد الإجراءات المسجلة حتى الآن: ${n}`,
    recordingHint: 'اعمل في علامة التبويب تلك كالمعتاد. عد إلى هنا واضغط إيقاف عند الانتهاء.',
    stop: 'إيقاف ومراجعة',
    discard: 'تجاهل',
    discardHint: 'التجاهل يحذف التسجيل. لا يُحفظ أي شيء ولا يُرسل.',
    discarded: 'تم تجاهل التسجيل. لم يُحفظ أو يُرسل أي شيء.',
    recorderStopped: x => `توقف التسجيل: ${x}`,
    previewTitle: 'راجع ما تم تسجيله',
    previewHint:
      'لم يُحفظ أو يُرسل شيء بعد. راجع كل الحقول، بما فيها الروابط واسم الملف. اختر «إخفاء» في كل موضع تظهر فيه معلومات حساسة. إذا كانت القيمة حرفًا أو حرفين، فلن تُخفى إلا في الحقل المحدد.',
    noSteps: 'لم تُسجَّل أي إجراءات في علامة التبويب تلك.',
    stepClick: 'نقر',
    stepInput: 'كتابة',
    stepEnter: 'ضغط Enter',
    stepNavigate: 'انتقال إلى',
    stepManual: 'خطوة',
    hidden: 'مخفي',
    hide: 'إخفاء',
    startUrl: 'صفحة البداية',
    startedAt: 'وقت التسجيل',
    fileName: 'اسم الملف',
    fieldUrl: 'عنوان الصفحة',
    fieldSelector: 'العنصر',
    fieldText: 'التسمية',
    fieldValue: 'المكتوب',
    atSeconds: s => `عند ${s} ث`,
    save: 'حفظ التسجيل',
    saving: 'جارٍ الحفظ…',
    savedTitle: n => `تم حفظ ${n} من الخطوات`,
    savedAt: x => `حُفظ على هذا الحاسوب في ${x}. لم يُرسل إلى أي مكان.`,
    transferTitle: 'قبل أن تعلّمه',
    transferBody: x =>
      `عند التعليم يُرسل هذا التسجيل (مع بقاء القيم المخفية مخفية) كرسالة محادثة إلى النموذج الذي تستخدمه هذه المحادثة (${x}). يقرأ هذا النموذج الخطوات ويكتب مهارة تكررها بأدوات المتصفح.`,
    transferUnknownModel: 'نموذجك النشط',
    teach: 'إرسال إلى ‎/learn',
    copy: 'نسخ سطر ‎/learn',
    copied: 'تم نسخ سطر ‎/learn',
    notNow: 'ليس الآن',
    sending: 'جارٍ الإرسال…',
    sendUnavailable:
      'لا يستطيع هذا الإصدار من Hermes Desktop تسليم السطر إلى محادثة، لذلك لم يُرسل شيء. انسخ سطر ‎/learn والصقه في محادثة.',
    sendFailed:
      'لم تستلم أي محادثة سطر ‎/learn، لذلك لم يُرسل شيء. ما زال التسجيل محفوظًا: انسخ السطر والصقه في محادثة.',
    sent: (a, m) => `أُرسل إلى ‎/learn في محادثة جديدة لـ ${a} على ${m}`,
    sendUnconfirmed:
      'ذهب السطر إلى محادثة جديدة، لكن لم يظهر أنها استلمته، فربما لم يُرسل. تحقّق من تلك المحادثة قبل الإرسال مرة أخرى؛ ما زال التسجيل محفوظًا.',
    sendWrongAgent:
      x => `لم تُفتح المحادثة الجديدة للوكيل ${x} الذي حفظ هذا التسجيل، لذلك لم يُرسل شيء. انسخ سطر ‎/learn والصقه في محادثة لـ ${x}.`,
    sendModelChanged:
      x => `تستخدم المحادثة الجديدة ${x} وليس النموذج المذكور أعلاه، لذلك لم يُرسل شيء. تحقّق من النموذج أعلاه ثم أرسل مرة أخرى.`,
    failed: x => `حدث خطأ: ${x}`,
    updateRecorder: 'حدّث workflow-record على هذا الوكيل قبل بدء التسجيل.',
    replaced: 'تم تجاهل هذا التسجيل أو استبداله في نافذة أخرى، لذلك لم يُنفَّذ عليه شيء. تعرض هذه الصفحة الآن التسجيل الحالي.',
    elsewhere: "ملف شخصي آخر يسجّل في هذا المتصفح. انتقل إلى ذلك الملف الشخصي لإيقاف التسجيل أو تجاهله أو حفظه؛ لا تُعرض علامة تبويبه وخطواته هنا.",
    otherProfile: "هذا التسجيل يخص ملفًا شخصيًا آخر، لذلك لم يُنفَّذ عليه شيء. انتقل إلى ذلك الملف الشخصي لإيقافه أو تجاهله أو حفظه.",
    backendOff:
      'المكوّن الإضافي workflow-record غير مفعّل لهذا الوكيل. فعّله من القدرات ← المكونات الإضافية (جزء الوكيل)، ثم أعد فتح هذه الصفحة.'
  }
}

// "Try on sample" strings, merged into every locale at registration.
const SAMPLE_LOCALES = {
  en: {
    sampleTitle: 'Try on sample',
    sampleHint:
      'Before trusting this draft, check it against a saved copy of the starting page and say what success looks like. Only that copy is read: nothing is loaded, clicked, typed or submitted, even if the recording submits a form.',
    samplePage: 'Sample page (HTML)',
    sampleFile: 'Load a saved page…',
    sampleExpect: 'Success check: the page shows',
    sampleRun: 'Try on sample',
    sampleRunning: 'Trying…',
    sampleVerified: 'Verified on sample',
    sampleUnverified: 'Unverified',
    sampleNotTried: 'Not tried on a sample yet, so this draft is unverified.',
    sampleNoCheck: 'Add a success check: without one the draft stays unverified.',
    sampleCheckPassed: x => `Your check passed: the sample shows “${x}”.`,
    sampleCheckFailed: x => `Your check failed: the sample does not show “${x}”.`,
    sampleCounts: (a, b, c) => `${a} simulated · ${b} skipped · ${c} failed`,
    sampleNothingDone: 'Nothing was loaded, clicked, typed or submitted.',
    sampleStale: 'You changed Hide choices after the try, so the draft is unverified again. Try it again.',
    outcome_simulated: 'Simulated',
    outcome_skipped: 'Skipped',
    outcome_failed: 'Failed',
    why_manual: 'A narrated step: nothing on the page to check.',
    why_hidden_element: 'Its element was hidden in review, so it cannot be looked up.',
    why_unreadable_selector: 'Its element is described in a form this check cannot read.',
    why_missing: 'Its element is not on the sample page.',
    why_label_changed: (a, b) => `The label changed: recorded “${a}”, the sample shows “${b}”.`,
    why_submit: 'Element and label match. Not clicked, so the form was not submitted.',
    why_click: 'Element and label match. Not clicked.',
    why_secret_input: 'The field is there. A hidden value comes from the vault at replay; nothing typed.',
    why_input: 'The field is there. Nothing typed.',
    why_enter: 'The element is there. Enter not pressed, so nothing was submitted.',
    why_navigate: 'A later page: the sample is one read-only page and nothing was loaded.',
    why_later_page: 'On a later page the sample does not include.',
    why_unknown: 'Not checkable on a sample page.'
  },
  de: {
    sampleTitle: 'An Beispiel testen',
    sampleHint:
      'Bevor du diesem Entwurf vertraust, prüfe ihn an einer gespeicherten Kopie der Startseite und gib an, woran Erfolg erkennbar ist. Nur diese Kopie wird gelesen: Nichts wird geladen, geklickt, getippt oder abgeschickt, auch wenn die Aufzeichnung ein Formular abschickt.',
    samplePage: 'Beispielseite (HTML)',
    sampleFile: 'Gespeicherte Seite laden…',
    sampleExpect: 'Erfolgsprüfung: Die Seite zeigt',
    sampleRun: 'An Beispiel testen',
    sampleRunning: 'Wird getestet…',
    sampleVerified: 'Am Beispiel bestätigt',
    sampleUnverified: 'Nicht bestätigt',
    sampleNotTried: 'Noch nicht an einem Beispiel getestet, daher ist dieser Entwurf nicht bestätigt.',
    sampleNoCheck: 'Füge eine Erfolgsprüfung hinzu: Ohne sie bleibt der Entwurf unbestätigt.',
    sampleCheckPassed: x => `Deine Prüfung ist bestanden: Das Beispiel zeigt „${x}“.`,
    sampleCheckFailed: x => `Deine Prüfung ist fehlgeschlagen: Das Beispiel zeigt „${x}“ nicht.`,
    sampleCounts: (a, b, c) => `${a} simuliert · ${b} übersprungen · ${c} fehlgeschlagen`,
    sampleNothingDone: 'Nichts wurde geladen, geklickt, getippt oder abgeschickt.',
    sampleStale: 'Du hast nach dem Test die Verbergen-Auswahl geändert, daher ist der Entwurf wieder unbestätigt. Teste ihn erneut.',
    outcome_simulated: 'Simuliert',
    outcome_skipped: 'Übersprungen',
    outcome_failed: 'Fehlgeschlagen',
    why_manual: 'Ein beschriebener Schritt: nichts auf der Seite zu prüfen.',
    why_hidden_element: 'Sein Element wurde in der Prüfung verborgen und kann nicht gesucht werden.',
    why_unreadable_selector: 'Sein Element ist in einer Form beschrieben, die diese Prüfung nicht lesen kann.',
    why_missing: 'Sein Element fehlt auf der Beispielseite.',
    why_label_changed: (a, b) => `Die Beschriftung hat sich geändert: aufgezeichnet „${a}“, das Beispiel zeigt „${b}“.`,
    why_submit: 'Element und Beschriftung passen. Nicht geklickt, das Formular wurde also nicht abgeschickt.',
    why_click: 'Element und Beschriftung passen. Nicht geklickt.',
    why_secret_input: 'Das Feld ist vorhanden. Ein verborgener Wert kommt bei der Wiedergabe aus dem Tresor; nichts getippt.',
    why_input: 'Das Feld ist vorhanden. Nichts getippt.',
    why_enter: 'Das Element ist vorhanden. Enter nicht gedrückt, also nichts abgeschickt.',
    why_navigate: 'Eine spätere Seite: Das Beispiel ist eine einzige schreibgeschützte Seite, nichts wurde geladen.',
    why_later_page: 'Auf einer späteren Seite, die das Beispiel nicht enthält.',
    why_unknown: 'Auf einer Beispielseite nicht prüfbar.'
  },
  es: {
    sampleTitle: 'Probar con una muestra',
    sampleHint:
      'Antes de confiar en este borrador, compruébalo con una copia guardada de la página inicial e indica cómo se ve el éxito. Solo se lee esa copia: no se carga, pulsa, escribe ni envía nada, aunque la grabación envíe un formulario.',
    samplePage: 'Página de muestra (HTML)',
    sampleFile: 'Cargar una página guardada…',
    sampleExpect: 'Comprobación de éxito: la página muestra',
    sampleRun: 'Probar con una muestra',
    sampleRunning: 'Probando…',
    sampleVerified: 'Verificado con la muestra',
    sampleUnverified: 'Sin verificar',
    sampleNotTried: 'Aún no se ha probado con una muestra, así que este borrador está sin verificar.',
    sampleNoCheck: 'Añade una comprobación de éxito: sin ella el borrador queda sin verificar.',
    sampleCheckPassed: x => `Tu comprobación pasó: la muestra muestra «${x}».`,
    sampleCheckFailed: x => `Tu comprobación falló: la muestra no muestra «${x}».`,
    sampleCounts: (a, b, c) => `${a} simulados · ${b} omitidos · ${c} fallidos`,
    sampleNothingDone: 'No se cargó, pulsó, escribió ni envió nada.',
    sampleStale: 'Cambiaste las opciones de Ocultar después de la prueba, así que el borrador vuelve a estar sin verificar. Pruébalo otra vez.',
    outcome_simulated: 'Simulado',
    outcome_skipped: 'Omitido',
    outcome_failed: 'Fallido',
    why_manual: 'Un paso narrado: nada que comprobar en la página.',
    why_hidden_element: 'Su elemento se ocultó en la revisión, así que no se puede buscar.',
    why_unreadable_selector: 'Su elemento está descrito de una forma que esta comprobación no puede leer.',
    why_missing: 'Su elemento no está en la página de muestra.',
    why_label_changed: (a, b) => `La etiqueta cambió: se grabó «${a}», la muestra muestra «${b}».`,
    why_submit: 'El elemento y la etiqueta coinciden. No se pulsó, así que el formulario no se envió.',
    why_click: 'El elemento y la etiqueta coinciden. No se pulsó.',
    why_secret_input: 'El campo está. Un valor oculto viene de la bóveda al reproducir; no se escribió nada.',
    why_input: 'El campo está. No se escribió nada.',
    why_enter: 'El elemento está. No se pulsó Intro, así que no se envió nada.',
    why_navigate: 'Una página posterior: la muestra es una sola página de solo lectura y no se cargó nada.',
    why_later_page: 'En una página posterior que la muestra no incluye.',
    why_unknown: 'No se puede comprobar en una página de muestra.'
  },
  fr: {
    sampleTitle: 'Essayer sur un exemple',
    sampleHint:
      'Avant de faire confiance à ce brouillon, vérifiez-le sur une copie enregistrée de la page de départ et indiquez à quoi ressemble la réussite. Seule cette copie est lue : rien n’est chargé, cliqué, saisi ni envoyé, même si l’enregistrement envoie un formulaire.',
    samplePage: 'Page d’exemple (HTML)',
    sampleFile: 'Charger une page enregistrée…',
    sampleExpect: 'Vérification de réussite : la page affiche',
    sampleRun: 'Essayer sur un exemple',
    sampleRunning: 'Essai…',
    sampleVerified: 'Vérifié sur l’exemple',
    sampleUnverified: 'Non vérifié',
    sampleNotTried: 'Pas encore essayé sur un exemple, ce brouillon n’est donc pas vérifié.',
    sampleNoCheck: 'Ajoutez une vérification de réussite : sans elle le brouillon reste non vérifié.',
    sampleCheckPassed: x => `Votre vérification a réussi : l’exemple affiche « ${x} ».`,
    sampleCheckFailed: x => `Votre vérification a échoué : l’exemple n’affiche pas « ${x} ».`,
    sampleCounts: (a, b, c) => `${a} simulées · ${b} ignorées · ${c} en échec`,
    sampleNothingDone: 'Rien n’a été chargé, cliqué, saisi ni envoyé.',
    sampleStale: 'Vous avez modifié les choix Masquer après l’essai, le brouillon n’est donc plus vérifié. Réessayez.',
    outcome_simulated: 'Simulée',
    outcome_skipped: 'Ignorée',
    outcome_failed: 'En échec',
    why_manual: 'Une étape décrite : rien à vérifier sur la page.',
    why_hidden_element: 'Son élément a été masqué lors de la relecture, il ne peut donc pas être retrouvé.',
    why_unreadable_selector: 'Son élément est décrit sous une forme que cette vérification ne sait pas lire.',
    why_missing: 'Son élément n’est pas sur la page d’exemple.',
    why_label_changed: (a, b) => `Le libellé a changé : enregistré « ${a} », l’exemple affiche « ${b} ».`,
    why_submit: 'Élément et libellé correspondent. Pas cliqué, le formulaire n’a donc pas été envoyé.',
    why_click: 'Élément et libellé correspondent. Pas cliqué.',
    why_secret_input: 'Le champ est là. Une valeur masquée vient du coffre lors de la relecture ; rien saisi.',
    why_input: 'Le champ est là. Rien saisi.',
    why_enter: 'L’élément est là. Entrée non pressée, donc rien envoyé.',
    why_navigate: 'Une page suivante : l’exemple est une seule page en lecture seule et rien n’a été chargé.',
    why_later_page: 'Sur une page suivante que l’exemple n’inclut pas.',
    why_unknown: 'Non vérifiable sur une page d’exemple.'
  },
  ja: {
    sampleTitle: 'サンプルで試す',
    sampleHint:
      'この下書きを信頼する前に、開始ページの保存コピーで確認し、成功の条件を指定してください。読み取るのはそのコピーだけです。録画にフォーム送信が含まれていても、読み込み・クリック・入力・送信は一切行いません。',
    samplePage: 'サンプルページ(HTML)',
    sampleFile: '保存したページを読み込む…',
    sampleExpect: '成功条件:ページに表示される文字',
    sampleRun: 'サンプルで試す',
    sampleRunning: '試しています…',
    sampleVerified: 'サンプルで確認済み',
    sampleUnverified: '未確認',
    sampleNotTried: 'まだサンプルで試していないため、この下書きは未確認です。',
    sampleNoCheck: '成功条件を追加してください。条件がないと下書きは未確認のままです。',
    sampleCheckPassed: x => `条件を満たしました:サンプルに「${x}」が表示されています。`,
    sampleCheckFailed: x => `条件を満たしていません:サンプルに「${x}」は表示されていません。`,
    sampleCounts: (a, b, c) => `シミュレート ${a} · スキップ ${b} · 失敗 ${c}`,
    sampleNothingDone: '読み込み・クリック・入力・送信は一切行っていません。',
    sampleStale: '試した後に非表示の選択を変更したため、下書きは再び未確認です。もう一度試してください。',
    outcome_simulated: 'シミュレート',
    outcome_skipped: 'スキップ',
    outcome_failed: '失敗',
    why_manual: '説明だけのステップです。ページ上で確認するものはありません。',
    why_hidden_element: '確認画面で要素を非表示にしたため、探せません。',
    why_unreadable_selector: 'この確認では読めない形式で要素が記述されています。',
    why_missing: '要素がサンプルページにありません。',
    why_label_changed: (a, b) => `ラベルが変わりました:録画時は「${a}」、サンプルでは「${b}」です。`,
    why_submit: '要素とラベルは一致。クリックしていないので、フォームは送信されていません。',
    why_click: '要素とラベルは一致。クリックはしていません。',
    why_secret_input: 'フィールドはあります。非表示の値は再生時に保管庫から入力されます。何も入力していません。',
    why_input: 'フィールドはあります。何も入力していません。',
    why_enter: '要素はあります。Enter は押していないので、何も送信されていません。',
    why_navigate: '後続のページです。サンプルは読み取り専用の 1 ページで、何も読み込んでいません。',
    why_later_page: 'サンプルに含まれない後続のページにあります。',
    why_unknown: 'サンプルページでは確認できません。'
  },
  zh: {
    sampleTitle: '用样例试一试',
    sampleHint:
      '在信任这份草稿之前,先用起始页的保存副本检查它,并说明成功的标准。只会读取该副本:不会加载、点击、输入或提交任何内容,即使录制中提交了表单。',
    samplePage: '样例页面(HTML)',
    sampleFile: '载入已保存的页面…',
    sampleExpect: '成功检查:页面显示',
    sampleRun: '用样例试一试',
    sampleRunning: '正在试…',
    sampleVerified: '已在样例上验证',
    sampleUnverified: '未验证',
    sampleNotTried: '尚未在样例上试过,因此这份草稿未验证。',
    sampleNoCheck: '请添加成功检查:没有它,草稿将保持未验证。',
    sampleCheckPassed: x => `你的检查已通过:样例显示“${x}”。`,
    sampleCheckFailed: x => `你的检查未通过:样例未显示“${x}”。`,
    sampleCounts: (a, b, c) => `模拟 ${a} · 跳过 ${b} · 失败 ${c}`,
    sampleNothingDone: '没有加载、点击、输入或提交任何内容。',
    sampleStale: '试过之后你更改了隐藏选项,因此草稿又变为未验证。请再试一次。',
    outcome_simulated: '模拟',
    outcome_skipped: '跳过',
    outcome_failed: '失败',
    why_manual: '叙述性步骤:页面上没有可检查的内容。',
    why_hidden_element: '它的元素在审阅时被隐藏,无法查找。',
    why_unreadable_selector: '它的元素以此检查无法读取的形式描述。',
    why_missing: '样例页面上没有它的元素。',
    why_label_changed: (a, b) => `标签已更改:录制时为“${a}”,样例显示“${b}”。`,
    why_submit: '元素和标签一致。未点击,因此表单未提交。',
    why_click: '元素和标签一致。未点击。',
    why_secret_input: '字段存在。隐藏的值在回放时从保管库填入;未输入任何内容。',
    why_input: '字段存在。未输入任何内容。',
    why_enter: '元素存在。未按回车,因此未提交任何内容。',
    why_navigate: '后续页面:样例是单个只读页面,未加载任何内容。',
    why_later_page: '位于样例未包含的后续页面。',
    why_unknown: '无法在样例页面上检查。'
  },
  'zh-hant': {
    sampleTitle: '用範例試一試',
    sampleHint:
      '在信任這份草稿之前,先用起始頁的儲存副本檢查它,並說明成功的標準。只會讀取該副本:不會載入、點擊、輸入或送出任何內容,即使錄製中送出了表單。',
    samplePage: '範例頁面(HTML)',
    sampleFile: '載入已儲存的頁面…',
    sampleExpect: '成功檢查:頁面顯示',
    sampleRun: '用範例試一試',
    sampleRunning: '正在試…',
    sampleVerified: '已在範例上驗證',
    sampleUnverified: '未驗證',
    sampleNotTried: '尚未在範例上試過,因此這份草稿未驗證。',
    sampleNoCheck: '請加入成功檢查:沒有它,草稿將保持未驗證。',
    sampleCheckPassed: x => `你的檢查已通過:範例顯示「${x}」。`,
    sampleCheckFailed: x => `你的檢查未通過:範例未顯示「${x}」。`,
    sampleCounts: (a, b, c) => `模擬 ${a} · 略過 ${b} · 失敗 ${c}`,
    sampleNothingDone: '沒有載入、點擊、輸入或送出任何內容。',
    sampleStale: '試過之後你變更了隱藏選項,因此草稿又變為未驗證。請再試一次。',
    outcome_simulated: '模擬',
    outcome_skipped: '略過',
    outcome_failed: '失敗',
    why_manual: '敘述性步驟:頁面上沒有可檢查的內容。',
    why_hidden_element: '它的元素在檢閱時被隱藏,無法尋找。',
    why_unreadable_selector: '它的元素以此檢查無法讀取的形式描述。',
    why_missing: '範例頁面上沒有它的元素。',
    why_label_changed: (a, b) => `標籤已變更:錄製時為「${a}」,範例顯示「${b}」。`,
    why_submit: '元素和標籤一致。未點擊,因此表單未送出。',
    why_click: '元素和標籤一致。未點擊。',
    why_secret_input: '欄位存在。隱藏的值在重播時從保管庫填入;未輸入任何內容。',
    why_input: '欄位存在。未輸入任何內容。',
    why_enter: '元素存在。未按 Enter,因此未送出任何內容。',
    why_navigate: '後續頁面:範例是單一唯讀頁面,未載入任何內容。',
    why_later_page: '位於範例未包含的後續頁面。',
    why_unknown: '無法在範例頁面上檢查。'
  },
  ru: {
    sampleTitle: 'Проверить на образце',
    sampleHint:
      'Прежде чем доверять этому черновику, проверьте его на сохранённой копии начальной страницы и укажите, как выглядит успех. Читается только эта копия: ничего не загружается, не нажимается, не вводится и не отправляется, даже если запись отправляет форму.',
    samplePage: 'Страница-образец (HTML)',
    sampleFile: 'Загрузить сохранённую страницу…',
    sampleExpect: 'Проверка успеха: страница показывает',
    sampleRun: 'Проверить на образце',
    sampleRunning: 'Проверяем…',
    sampleVerified: 'Проверено на образце',
    sampleUnverified: 'Не проверено',
    sampleNotTried: 'Ещё не проверено на образце, поэтому черновик не проверен.',
    sampleNoCheck: 'Добавьте проверку успеха: без неё черновик остаётся непроверенным.',
    sampleCheckPassed: x => `Ваша проверка пройдена: образец показывает «${x}».`,
    sampleCheckFailed: x => `Ваша проверка не пройдена: образец не показывает «${x}».`,
    sampleCounts: (a, b, c) => `смоделировано ${a} · пропущено ${b} · с ошибкой ${c}`,
    sampleNothingDone: 'Ничего не загружено, не нажато, не введено и не отправлено.',
    sampleStale: 'После проверки вы изменили выбор «Скрыть», поэтому черновик снова не проверен. Проверьте ещё раз.',
    outcome_simulated: 'Смоделировано',
    outcome_skipped: 'Пропущено',
    outcome_failed: 'Ошибка',
    why_manual: 'Описанный шаг: на странице нечего проверять.',
    why_hidden_element: 'Его элемент скрыт при просмотре, поэтому его нельзя найти.',
    why_unreadable_selector: 'Его элемент описан в форме, которую эта проверка не умеет читать.',
    why_missing: 'Его элемента нет на странице-образце.',
    why_label_changed: (a, b) => `Подпись изменилась: записано «${a}», образец показывает «${b}».`,
    why_submit: 'Элемент и подпись совпадают. Не нажато, поэтому форма не отправлена.',
    why_click: 'Элемент и подпись совпадают. Не нажато.',
    why_secret_input: 'Поле на месте. Скрытое значение при воспроизведении берётся из хранилища; ничего не введено.',
    why_input: 'Поле на месте. Ничего не введено.',
    why_enter: 'Элемент на месте. Enter не нажат, поэтому ничего не отправлено.',
    why_navigate: 'Следующая страница: образец — одна страница только для чтения, ничего не загружено.',
    why_later_page: 'На следующей странице, которой нет в образце.',
    why_unknown: 'Нельзя проверить на странице-образце.'
  },
  ar: {
    sampleTitle: 'جرّب على عيّنة',
    sampleHint:
      'قبل الوثوق بهذه المسودة، تحقّق منها على نسخة محفوظة من صفحة البداية وحدّد شكل النجاح. تُقرأ تلك النسخة فقط: لا يُحمَّل شيء ولا يُنقر ولا يُكتب ولا يُرسل، حتى لو كان التسجيل يرسل نموذجًا.',
    samplePage: 'صفحة العيّنة (HTML)',
    sampleFile: 'تحميل صفحة محفوظة…',
    sampleExpect: 'فحص النجاح: تعرض الصفحة',
    sampleRun: 'جرّب على عيّنة',
    sampleRunning: 'جارٍ التجربة…',
    sampleVerified: 'تم التحقق على العيّنة',
    sampleUnverified: 'غير مُتحقَّق منها',
    sampleNotTried: 'لم تُجرَّب على عيّنة بعد، لذلك هذه المسودة غير مُتحقَّق منها.',
    sampleNoCheck: 'أضف فحص نجاح: من دونه تبقى المسودة غير مُتحقَّق منها.',
    sampleCheckPassed: x => `نجح فحصك: تعرض العيّنة «${x}».`,
    sampleCheckFailed: x => `فشل فحصك: لا تعرض العيّنة «${x}».`,
    sampleCounts: (a, b, c) => `${a} محاكاة · ${b} متخطّاة · ${c} فاشلة`,
    sampleNothingDone: 'لم يُحمَّل شيء ولم يُنقر ولم يُكتب ولم يُرسل.',
    sampleStale: 'غيّرت خيارات الإخفاء بعد التجربة، لذلك عادت المسودة غير مُتحقَّق منها. جرّبها مرة أخرى.',
    outcome_simulated: 'محاكاة',
    outcome_skipped: 'متخطّاة',
    outcome_failed: 'فاشلة',
    why_manual: 'خطوة موصوفة: لا شيء للتحقق منه في الصفحة.',
    why_hidden_element: 'أُخفي عنصرها في المراجعة، لذلك لا يمكن البحث عنه.',
    why_unreadable_selector: 'عنصرها موصوف بصيغة لا يستطيع هذا الفحص قراءتها.',
    why_missing: 'عنصرها غير موجود في صفحة العيّنة.',
    why_label_changed: (a, b) => `تغيّرت التسمية: سُجّلت «${a}»، وتعرض العيّنة «${b}».`,
    why_submit: 'العنصر والتسمية متطابقان. لم يُنقر، لذلك لم يُرسل النموذج.',
    why_click: 'العنصر والتسمية متطابقان. لم يُنقر.',
    why_secret_input: 'الحقل موجود. تأتي القيمة المخفية من الخزنة عند الإعادة؛ لم يُكتب شيء.',
    why_input: 'الحقل موجود. لم يُكتب شيء.',
    why_enter: 'العنصر موجود. لم يُضغط Enter، لذلك لم يُرسل شيء.',
    why_navigate: 'صفحة لاحقة: العيّنة صفحة واحدة للقراءة فقط ولم يُحمَّل شيء.',
    why_later_page: 'في صفحة لاحقة لا تتضمنها العيّنة.',
    why_unknown: 'لا يمكن التحقق منها في صفحة عيّنة.'
  }
}
for (const [lang, strings] of Object.entries(SAMPLE_LOCALES)) LOCALES[lang] = { ...LOCALES[lang], ...strings }

// One shared view of the backend session for the page and the titlebar chip.
const BLANK = { id: '', rev: 0, instance: '', state: 'idle', tab: {}, events: 0, error: '' }
const $teach = atom(BLANK)
// States in which a recording exists (and the indicator stays up).
const ACTIVE = new Set(['starting', 'recording', 'stopping', 'preview'])

// Whether a backend status may replace the one on screen. Polls and actions race: a /status
// answer sent before a Stop can land after it and would flip the page back to "recording".
// `rev` only grows within one backend `instance`; a new instance (backend restarted) always wins.
export function isNewerStatus(prev, next) {
  if (!next || typeof next.instance !== 'string' || !next.instance || !Number.isSafeInteger(next.rev) || next.rev < 0) return false
  if (next.state !== 'idle' && (!ACTIVE.has(next.state) || typeof next.id !== 'string' || !next.id)) return false
  if (!prev || prev.instance !== next.instance) return true
  return Number(next.rev) >= Number(prev.rev)
}

const applyStatus = res => {
  if (isNewerStatus($teach.get(), res)) $teach.set(res)
  return res
}

// ctx.rest follows the focused chat's agent, so a profile or connection switch sends the next request
// to another profile (on a shared backend, the same process). A status asked for before the switch
// describes the old profile's view and is dropped; the backend refuses the other profile anyway.
// Every answer, and every follow-up request, is checked against the generation it was asked in.
// A switch also drops what the page retained for the old agent at once (its recording, tab list and
// saved card), before the new agent's status arrives.
let routeGen = 0
const $route = atom(0)
export const routeGeneration = () => routeGen
export function noteRouteChange() {
  routeGen += 1
  $teach.set(BLANK)
  $route.set(routeGen)
  return routeGen
}
const applyIfCurrent = gen => res => (gen === routeGen ? applyStatus(res) : res)

// The (connection, profile) ctx.rest rides right now: the focused owner, else the window's ambient
// agent. A change in it is a route change; a recomputed but equal owner is not.
export function routeKey(h) {
  const s = h?.state
  const read = a => (typeof a?.get === 'function' ? a.get() : null)
  const owner = read(s?.focusedSessionOwner)
  return [owner?.connectionId ?? '', owner?.profile ?? '', read(s?.profile) ?? '', read(s?.connectionId) ?? ''].join('\n')
}
const refreshStatus = ctx => {
  const gen = routeGen
  return ctx
    .rest('/status')
    .then(applyIfCurrent(gen))
    .catch(() => {})
}

// Stop / discard / save act on exactly the recording this window shows: the backend refuses
// (409 stale) when another window or a discard has replaced it since.
export function teachRequest(ctx, path, status, extra = {}) {
  return ctx.rest(path, { method: 'POST', body: { ...extra, recording: status?.id || '' } })
}

const isStale = err => {
  const detail = err && typeof err === 'object' ? err.detail : null
  return !!detail && typeof detail === 'object' && (detail.code === 'stale' || detail.code === 'discarded')
}
const isOtherProfile = err => {
  const detail = err && typeof err === 'object' ? err.detail : null
  return !!detail && typeof detail === 'object' && detail.code === 'other_profile'
}
// The just-saved recording stays offered after the page unmounts (a failed handoff comes back to it).
const $saved = atom(null)

const errorText = err => {
  const detail = err && typeof err === 'object' ? err.detail || err.message : String(err ?? '')
  if (detail && typeof detail === 'object') return String(detail.message || detail.code || '')
  return String(detail || '')
}

const stepLabel = (t, step) =>
  ({
    click: t('stepClick'),
    input: t('stepInput'),
    enter: t('stepEnter'),
    navigate: t('stepNavigate'),
    manual: t('stepManual')
  })[step.type] || step.type

const card = { border: '1px solid var(--ui-stroke-secondary)', borderRadius: 8, padding: 12 }
const row = { display: 'flex', alignItems: 'center', gap: 8 }
const muted = { color: 'var(--ui-text-tertiary)' }
const recordingDot = {
  display: 'inline-block',
  width: 9,
  height: 9,
  borderRadius: '50%',
  background: 'var(--dt-destructive, currentColor)'
}

// A refused action brings the page back in line with the backend instead of leaving the old view up.
const refusal = (ctx, t, gen = routeGen) => err => {
  // Refused for an agent that is no longer in front: say nothing about it, re-read the current one.
  if (gen !== routeGen) return refreshStatus(ctx)
  if (isStale(err)) {
    host.notify({ kind: 'warning', message: t('replaced') })
  } else if (isOtherProfile(err)) {
    host.notify({ kind: 'warning', message: t('otherProfile') })
  } else {
    host.notifyError(err, t('failed', errorText(err)))
  }
  return refreshStatus(ctx)
}

function TabPicker({ t, ctx, onStarted, gen: shownGen }) {
  const [tabs, setTabs] = useState(null)
  const [error, setError] = useState('')
  const [chosen, setChosen] = useState('')
  const [busy, setBusy] = useState(false)

  const load = useCallback(() => {
    setTabs(null)
    const gen = routeGen
    ctx
      .rest('/tabs')
      .then(res => {
        if (gen !== routeGen) return
        setTabs(res.tabs || [])
        setError(res.error || '')
        setChosen(prev => ((res.tabs || []).some(tab => tab.id === prev) ? prev : ''))
      })
      .catch(err => {
        if (gen !== routeGen) return
        setTabs([])
        setError(errorText(err) || 'unavailable')
      })
  }, [ctx])

  useEffect(load, [load])

  const start = () => {
    // The picker, its tab and the preflight all belong to one route generation: a switch at any
    // point before /start leaves without starting anything (the tab id is the old agent's pick).
    const gen = routeGen
    if (gen !== shownGen) return
    setBusy(true)
    // A connection switch can leave a tab picker from a newer backend on screen.
    ctx
      .rest('/status')
      .then(status => {
        if (gen !== routeGen) return
        if (!isNewerStatus(null, status)) {
          host.notify({ kind: 'warning', message: t('updateRecorder') })
          return
        }
        if (status.state !== 'idle' || status.instance !== $teach.get().instance) return onStarted(status)
        return ctx.rest('/start', { method: 'POST', body: { tab: chosen } }).then(applyIfCurrent(gen))
      })
      .catch(refusal(ctx, t, gen))
      .finally(() => setBusy(false))
  }

  if (tabs !== null && error && !tabs.length) {
    return jsxs('div', {
      'data-teach-state': 'no-browser',
      style: card,
      children: [
        jsx('div', { className: 'font-medium', children: t('noBrowser') }),
        jsx('p', { className: 'text-sm', style: muted, children: t('noBrowserHint', error) }),
        jsx(Button, { variant: 'secondary', size: 'sm', onClick: load, children: t('refresh') })
      ]
    })
  }

  return jsxs('div', {
    'data-teach-state': 'idle',
    style: { ...card, display: 'flex', flexDirection: 'column', gap: 8 },
    children: [
      jsxs('div', {
        style: { ...row, justifyContent: 'space-between' },
        children: [
          jsx('div', { className: 'font-medium', children: t('pickTab') }),
          jsx(Button, { variant: 'ghost', size: 'sm', onClick: load, children: t('refresh') })
        ]
      }),
      jsx('p', { className: 'text-sm', style: muted, children: t('pickTabHint') }),
      tabs === null
        ? jsx('p', { className: 'text-sm', style: muted, children: '…' })
        : tabs.length === 0
          ? jsx('p', { className: 'text-sm', style: muted, children: t('noTabs') })
          : jsx('div', {
              role: 'radiogroup',
              'aria-label': t('pickTab'),
              style: { display: 'flex', flexDirection: 'column', gap: 4 },
              children: tabs.map(tab =>
                jsxs(
                  'label',
                  {
                    'data-teach-tab': tab.url,
                    style: { ...row, padding: '6px 8px', borderRadius: 6, cursor: 'pointer',
                      background: chosen === tab.id ? 'var(--ui-bg-quaternary)' : 'transparent' },
                    children: [
                      jsx('input', {
                        type: 'radio',
                        name: 'workflow-record-tab',
                        checked: chosen === tab.id,
                        onChange: () => setChosen(tab.id)
                      }),
                      jsxs('span', {
                        style: { display: 'flex', flexDirection: 'column', minWidth: 0 },
                        children: [
                          jsx('span', { className: 'text-sm truncate', children: tab.title || t('untitled') }),
                          jsx('span', { className: 'text-xs truncate', style: muted, children: tab.url })
                        ]
                      })
                    ]
                  },
                  tab.id
                )
              )
            }),
      jsx('div', {
        children: jsx(Button, {
          disabled: !chosen || busy,
          onClick: start,
          children: jsxs('span', {
            style: row,
            children: [jsx(Codicon, { name: 'record' }), busy ? t('starting') : t('start')]
          })
        })
      })
    ]
  })
}

function Recording({ t, ctx, status, onChange }) {
  const [pending, setBusy] = useState(false)
  // While another window stops this recording, its buttons wait for the preview.
  const busy = pending || status.state !== 'recording'
  const act = (path, after) => {
    const gen = routeGen
    setBusy(true)
    teachRequest(ctx, path, status)
      .then(res => {
        // An answer for an agent that is no longer in front never paints this one's page.
        if (gen !== routeGen) return
        onChange(res)
        after?.()
      })
      .catch(refusal(ctx, t, gen))
      .finally(() => setBusy(false))
  }
  if (status.state === 'starting') {
    return jsxs('div', {
      'data-teach-state': 'starting',
      style: { ...card, display: 'flex', flexDirection: 'column', gap: 8 },
      children: [
        jsx('div', { className: 'font-medium', children: t('starting') }),
        jsx('div', {
          children: jsx(Button, {
            variant: 'ghost',
            disabled: pending,
            onClick: () => act('/discard', () => host.notify({ kind: 'info', message: t('discarded') })),
            children: t('discard')
          })
        })
      ]
    })
  }
  return jsxs('div', {
    'data-teach-state': status.state,
    style: { ...card, display: 'flex', flexDirection: 'column', gap: 8 },
    children: [
      jsxs('div', {
        style: row,
        children: [jsx('span', { style: recordingDot }), jsx('span', { className: 'font-medium', children: t('recordingTab') })]
      }),
      jsxs('div', {
        style: { display: 'flex', flexDirection: 'column' },
        children: [
          jsx('span', { 'data-teach-recording-title': true, className: 'text-sm', children: status.tab.title || t('untitled') }),
          jsx('span', { className: 'text-xs', style: muted, children: status.tab.url })
        ]
      }),
      jsx('p', { 'data-teach-count': status.events, className: 'text-sm', children: t('stepsSoFar', status.events) }),
      status.error ? jsx('p', { className: 'text-sm', children: t('recorderStopped', status.error) }) : null,
      jsx('p', { className: 'text-sm', style: muted, children: t('recordingHint') }),
      jsxs('div', {
        style: row,
        children: [
          jsx(Button, { disabled: busy, onClick: () => act('/stop'), children: t('stop') }),
          jsx(Button, {
            variant: 'ghost',
            disabled: pending,
            onClick: () => act('/discard', () => host.notify({ kind: 'info', message: t('discarded') })),
            children: t('discard')
          })
        ]
      })
    ]
  })
}

// One saved field in the preview, shown in full, with a Hide box unless it is already masked.
function FieldRow({ label, value, hidden, masked, t, onToggle, attr }) {
  return jsxs('div', {
    style: { ...row, flexWrap: 'wrap', alignItems: 'baseline' },
    children: [
      jsx('span', { className: 'text-xs', style: { ...muted, minWidth: 96 }, children: label }),
      masked
        ? jsx(Badge, { variant: 'muted', children: t('hidden') })
        : jsx('code', { [attr]: true, style: { wordBreak: 'break-all', flex: '1 1 240px' }, children: hidden ? '••••' : value }),
      masked || !onToggle
        ? null
        : jsxs('label', {
            style: { ...row, gap: 4, cursor: 'pointer' },
            children: [jsx('input', { type: 'checkbox', checked: hidden, onChange: onToggle }), t('hide')]
          })
    ]
  })
}

const STEP_FIELDS = [
  ['url', 'fieldUrl'],
  ['selector', 'fieldSelector'],
  ['text', 'fieldText']
]

// The body /review and /save both take for these Hide ticks: typed values by step index, the rest by key.
export function saveChoices(preview, hide) {
  const keys = [...hide]
  return {
    slug: preview?.name || 'recording',
    redact: keys.filter(k => k.endsWith('.value')).map(k => Number(k.split('.')[0])),
    hide: keys.filter(k => !k.endsWith('.value'))
  }
}
export const reviewKey = hide => JSON.stringify([...hide].sort())

// What the review screen shows. With nothing ticked, the preview is the file as it stands. Once
// something is ticked, every other field (the next page's URL, a link selector, a button label,
// the file name) is shown as the backend's /review returned it: the saver's own scrubber, so a
// value hidden in one field is masked wherever the file would mask it. `ready` is false until the
// review for exactly these ticks has arrived (Save waits for it).
export function reviewedView(preview, hide, review) {
  preview = preview || {}
  if (!hide.size) return { preview, ready: true }
  const ready = review?.key === reviewKey(hide)
  const scrubbed = review?.preview
  if (!scrubbed) return { preview, ready }
  const byIndex = new Map((scrubbed.steps || []).map(step => [step.index, step]))
  const steps = (preview.steps || []).map(step => {
    const out = byIndex.get(step.index)
    if (!out) return step
    // Index, type and the recorder's own masking stay the preview's: a value the user ticked is
    // still theirs to untick, not a recorder-masked field.
    const merged = { ...step }
    for (const k of ['url', 'selector', 'text', 'value']) if (k in out) merged[k] = out[k]
    return merged
  })
  return { preview: { ...preview, url: scrubbed.url ?? preview.url, name: scrubbed.name || preview.name, steps }, ready }
}

// The sample verdict as the page should show it: a result tried with other Hide choices than the
// ones on screen does not vouch for what Save would write.
export function sampleVerdict(result, hideKey) {
  if (!result) return { state: 'untried', verified: false }
  if (result.key !== hideKey) return { state: 'stale', verified: false }
  return { state: 'tried', verified: !!result.verified }
}

const OUTCOME_VARIANT = { simulated: 'success', skipped: 'muted', failed: 'destructive' }

// "Try on sample": check the draft against a saved copy of the starting page and the user's own
// success check. The backend reads that copy only; nothing is loaded, clicked, typed or submitted.
function SampleTry({ t, ctx, status, choices, hideKey, steps, result, onResult }) {
  const [page, setPage] = useState('')
  const [expect, setExpect] = useState('')
  const [busy, setBusy] = useState(false)
  const verdict = sampleVerdict(result, hideKey)
  const run = () => {
    const gen = routeGen
    setBusy(true)
    teachRequest(ctx, '/sample', status, { ...choices, sample: page, expect })
      .then(res => {
        if (gen === routeGen && res?.id === status.id) onResult({ ...res, key: hideKey })
      })
      .catch(refusal(ctx, t, gen))
      .finally(() => setBusy(false))
  }
  const loadFile = e => {
    const file = e?.target?.files?.[0]
    if (file && typeof file.text === 'function') file.text().then(setPage)
  }
  const byIndex = new Map((verdict.state === 'tried' ? result.steps || [] : []).map(s => [s.index, s]))
  const why = s => (s.code === 'label_changed' ? t('why_label_changed', s.recorded, s.shown) : t(`why_${s.code}`))
  return jsxs('div', {
    'data-teach-sample': verdict.state,
    'data-teach-verified': verdict.verified ? 'true' : 'false',
    style: { ...card, display: 'flex', flexDirection: 'column', gap: 8 },
    children: [
      jsxs('div', {
        style: row,
        children: [
          jsx('span', { className: 'font-medium', children: t('sampleTitle') }),
          jsx(Badge, { variant: verdict.verified ? 'success' : 'warn', children: verdict.verified ? t('sampleVerified') : t('sampleUnverified') })
        ]
      }),
      jsx('p', { className: 'text-sm', style: muted, children: t('sampleHint') }),
      jsxs('label', {
        style: { display: 'flex', flexDirection: 'column', gap: 4 },
        className: 'text-xs',
        children: [
          t('samplePage'),
          jsx('textarea', {
            'data-teach-sample-page': true,
            rows: 4,
            value: page,
            spellCheck: false,
            onChange: e => setPage(e.target.value),
            style: { fontFamily: 'var(--font-mono, monospace)', fontSize: 12, width: '100%' }
          })
        ]
      }),
      jsxs('label', { className: 'text-xs', style: { ...row, ...muted }, children: [t('sampleFile'), jsx('input', { type: 'file', accept: '.html,.htm,text/html', onChange: loadFile })] }),
      jsxs('label', {
        style: { display: 'flex', flexDirection: 'column', gap: 4 },
        className: 'text-xs',
        children: [
          t('sampleExpect'),
          jsx('input', { 'data-teach-sample-expect': true, type: 'text', value: expect, onChange: e => setExpect(e.target.value) })
        ]
      }),
      jsx('div', {
        style: row,
        children: jsx(Button, { variant: 'secondary', disabled: busy || !page.trim() || steps.length === 0, onClick: run, children: busy ? t('sampleRunning') : t('sampleRun') })
      }),
      verdict.state === 'untried' ? jsx('p', { className: 'text-xs', style: muted, children: t('sampleNotTried') }) : null,
      verdict.state === 'stale' ? jsx('p', { className: 'text-xs', 'data-teach-sample-stale': true, children: t('sampleStale') }) : null,
      verdict.state === 'tried'
        ? jsxs('div', {
            'data-teach-sample-result': true,
            style: { display: 'flex', flexDirection: 'column', gap: 6 },
            children: [
              jsx('p', {
                className: 'text-sm',
                'data-teach-sample-check': result.check?.passed ? 'passed' : 'failed',
                children: !result.check?.expect
                  ? t('sampleNoCheck')
                  : result.check.passed
                    ? t('sampleCheckPassed', result.check.expect)
                    : t('sampleCheckFailed', result.check.expect)
              }),
              jsx('p', {
                className: 'text-xs',
                style: muted,
                children: `${t('sampleCounts', result.counts?.simulated ?? 0, result.counts?.skipped ?? 0, result.counts?.failed ?? 0)} · ${t('sampleNothingDone')}`
              }),
              jsx('ol', {
                style: { display: 'flex', flexDirection: 'column', gap: 4, margin: 0, paddingLeft: 18 },
                children: steps.map(step => {
                  const s = byIndex.get(step.index)
                  if (!s) return null
                  return jsxs(
                    'li',
                    {
                      'data-teach-sample-step': s.outcome,
                      className: 'text-sm',
                      style: { ...row, alignItems: 'baseline', flexWrap: 'wrap' },
                      children: [
                        jsx(Badge, { variant: OUTCOME_VARIANT[s.outcome] || 'muted', children: t(`outcome_${s.outcome}`) }),
                        jsx('span', { className: 'font-medium', children: stepLabel(t, step) }),
                        jsx('span', { className: 'text-xs', style: muted, children: why(s) })
                      ]
                    },
                    step.index
                  )
                })
              })
            ]
          })
        : null
    ]
  })
}

function Preview({ t, ctx, status, onChange, onSaved }) {
  // Hide keys: "url" (starting page), "name" (file name), "<index>.<url|selector|text|value>".
  const [hide, setHide] = useState(() => new Set())
  const [busy, setBusy] = useState(false)
  const [review, setReview] = useState(null)
  const [sample, setSample] = useState(null)
  const base = status.preview || {}
  const hideKey = reviewKey(hide)
  useEffect(() => {
    if (!hide.size) return
    const gen = routeGen
    let live = true
    teachRequest(ctx, '/review', status, saveChoices(base, hide))
      .then(res => {
        if (live && gen === routeGen && res?.id === status.id) setReview({ key: hideKey, preview: res.preview })
      })
      .catch(err => live && refusal(ctx, t, gen)(err))
    return () => {
      live = false
    }
  }, [hideKey])
  const { preview, ready } = reviewedView(base, hide, review)
  const steps = preview.steps || []
  const toggle = key =>
    setHide(prev => {
      const next = new Set(prev)
      next.has(key) ? next.delete(key) : next.add(key)
      return next
    })
  const discard = () => {
    const gen = routeGen
    setBusy(true)
    teachRequest(ctx, '/discard', status)
      .then(res => {
        if (gen !== routeGen) return
        onChange(res)
        host.notify({ kind: 'info', message: t('discarded') })
      })
      .catch(refusal(ctx, t, gen))
      .finally(() => setBusy(false))
  }
  const save = () => {
    setBusy(true)
    // Capture the agent the save rides (its Desktop identity: a backend may know it by another
    // name) and the route generation. The saved card is only ever shown, copied or sent while that
    // same agent is in front; a switch before the answer leaves it waiting for that agent.
    const gen = routeGen
    const focused = recordingOwner(host)
    teachRequest(ctx, '/save', status, saveChoices(base, hide))
      .then(res => onSaved({ ...res, owner: savedOwner(focused, res), shownFor: focused, gen }))
      .catch(refusal(ctx, t, gen))
      .finally(() => setBusy(false))
  }
  const field = (key, label, value, attr, masked = false) =>
    jsx(FieldRow, { label, value, hidden: hide.has(key), masked, t, attr, onToggle: () => toggle(key) }, key)
  return jsxs('div', {
    'data-teach-state': 'preview',
    'data-teach-reviewed': ready ? 'true' : 'false',
    style: { ...card, display: 'flex', flexDirection: 'column', gap: 8 },
    children: [
      jsx('div', { className: 'font-medium', children: t('previewTitle') }),
      jsx('p', { className: 'text-sm', style: muted, children: t('previewHint') }),
      jsxs('div', {
        'data-teach-meta': true,
        style: { display: 'flex', flexDirection: 'column', gap: 4 },
        children: [
          field('url', t('startUrl'), preview.url || '', 'data-teach-start-url'),
          field('name', t('fileName'), `${preview.name || 'recording'}-…json`, 'data-teach-file-name'),
          jsx(FieldRow, { label: t('startedAt'), value: preview.started_at || '', t, attr: 'data-teach-started-at' })
        ]
      }),
      steps.length === 0
        ? jsx('p', { className: 'text-sm', children: t('noSteps') })
        : jsx('ol', {
            style: { display: 'flex', flexDirection: 'column', gap: 8, margin: 0, paddingLeft: 18 },
            children: steps.map(step =>
              jsx(
                'li',
                {
                  'data-teach-step': step.type,
                  'data-teach-masked': step.masked ? 'true' : 'false',
                  className: 'text-sm',
                  children: jsxs('div', {
                    style: { display: 'flex', flexDirection: 'column', gap: 2 },
                    children: [
                      jsxs('div', {
                        style: row,
                        children: [
                          jsx('span', { className: 'font-medium', children: stepLabel(t, step) }),
                          typeof step.t === 'number' ? jsx('span', { className: 'text-xs', style: muted, children: t('atSeconds', step.t) }) : null
                        ]
                      }),
                      ...STEP_FIELDS.filter(([k]) => typeof step[k] === 'string' && step[k]).map(([k, label]) =>
                        field(`${step.index}.${k}`, t(label), step[k], `data-teach-${k}`)
                      ),
                      step.type === 'input'
                        ? field(`${step.index}.value`, t('fieldValue'), step.value, 'data-teach-value', step.masked)
                        : null
                    ]
                  })
                },
                step.index
              )
            )
          }),
      jsx(SampleTry, { t, ctx, status, choices: saveChoices(base, hide), hideKey, steps, result: sample, onResult: setSample }),
      jsxs('div', {
        style: row,
        children: [
          jsx(Button, { disabled: busy || !ready || steps.length === 0, onClick: save, children: busy ? t('saving') : t('save') }),
          jsx(Button, { variant: 'ghost', disabled: busy, onClick: discard, children: t('discard') })
        ]
      }),
      jsx('p', { className: 'text-xs', style: muted, children: t('discardHint') })
    ]
  })
}

// The agent a plugin backend call rides (ctx.rest follows the focused chat's owner): read when the
// save is requested, so the saved file's owner travels with it. Null when the host cannot say.
export function recordingOwner(h) {
  const owner = h?.state?.focusedSessionOwner?.get?.()
  const profile = typeof owner?.profile === 'string' ? owner.profile.trim() : ''
  return profile ? { profile, connectionId: String(owner.connectionId ?? '') } : null
}

// The agent a saved recording is handed to: the profile the backend bound when the recording
// started (it refuses every other profile), on the connection the save rode. Older backends do not
// name it, so the focused agent at save time stands in.
export function savedOwner(focused, res) {
  const bound = typeof res?.profile === 'string' ? res.profile.trim() : ''
  if (!bound) return focused
  return { profile: bound, connectionId: String(focused?.connectionId ?? '') }
}

const sameOwner = (a, b) => Boolean(a && b && a.profile === b.profile && a.connectionId === b.connectionId)

// An owner named by its backend profile (an SSH source pinned to a remote profile answers as
// `backend-a` for the Desktop agent `work`): the one route on that connection targeting it. Two
// Desktop agents sharing that backend name are ambiguous, and nothing is picked.
function backendAlias(routes, owner) {
  const hits = routes.filter(r => r?.connectionId === owner.connectionId && r?.targetProfile === owner.profile)
  return hits.length === 1 ? hits[0] : null
}

// Whether the saved card may be on screen, copied or sent right now: only while the agent it was
// saved for is in front. Hosts that cannot name the focused agent cannot switch it either.
export function savedVisible(h, saved) {
  if (!saved) return false
  if (!saved.shownFor) return saved.gen === undefined || saved.gen === routeGen || !recordingOwner(h)
  return sameOwner(recordingOwner(h), saved.shownFor)
}

// Only the submission's own acceptance receipt proves it started. A busy chat may be unrelated.
export async function sendLearnToChat(h, line, owner, shownModel, opts = {}) {
  owner = owner ? { ...owner } : owner
  const wait = opts.wait ?? (ms => new Promise(resolve => setTimeout(resolve, ms)))
  if (typeof line !== 'string' || !line.trim()) return { result: 'empty' }
  const s = h?.state
  if (typeof h?.newChat !== 'function' || typeof h?.composer?.submitConfirmed !== 'function' ||
      ![s?.focusedSessionOwner, s?.model, s?.activeSessionId].every(a => typeof a?.get === 'function')) {
    return { result: 'unavailable' }
  }
  if (!owner?.profile) return { result: 'no-owner' }
  try {
    let route = owner.profile
    if (owner.connectionId) {
      const routes = await h.profileRoutes(owner.connectionId)
      route = routes.find(r => sameOwner(r, owner)) || backendAlias(routes, owner)
      if (!route) return { result: 'wrong-agent' }
      // The chat opens, and is checked, under the Desktop name of that agent.
      owner = { profile: route.profile, connectionId: route.connectionId }
    }
    await h.newChat(route)
  } catch {
    return { result: 'failed' }
  }
  const draft = s.activeSessionId.get()
  for (let i = 0; i < 20; i++) {
    const landed = recordingOwner(h)
    if (!sameOwner(landed, owner)) return { result: 'wrong-agent', agent: landed?.profile || '' }
    const model = String(s.model.get() || '')
    if (!model || model !== shownModel) return { result: 'model-changed', model }
    if (s.activeSessionId.get() !== draft) return { result: 'failed' }
    try {
      const receipt = await h.composer.submitConfirmed('new', line, { ...owner, model })
      if (receipt.status === 'accepted') return { result: 'sent', model, agent: owner.profile }
      if (receipt.status === 'mismatch') {
        return receipt.reason === 'model' ? { result: 'model-changed', model: receipt.actual?.model } : { result: 'wrong-agent' }
      }
      if (receipt.status !== 'unavailable') return { result: 'unconfirmed' }
      if (receipt.reason !== 'no-composer') return { result: 'failed' }
    } catch {
      return { result: 'unconfirmed' }
    }
    // The only retryable result guarantees no composer was mounted to receive the line.
    await wait(150)
  }
  return { result: 'failed' }
}

function Saved({ t, ctx, saved, onDone }) {
  const model = useValue(host.state.model)
  const [busy, setBusy] = useState(false)
  const agent = saved.shownFor?.profile || saved.owner?.profile || ''
  const teach = async () => {
    if (busy || !savedVisible(host, saved)) return
    setBusy(true)
    // The Desktop agent the save rode, by its Desktop name; the backend's name only when unknown.
    const out = await sendLearnToChat(host, saved.learn, saved.shownFor || saved.owner, model)
    if (out.result === 'sent') {
      host.notify({ kind: 'success', message: t('sent', out.agent || agent, out.model) })
      onDone()
      return
    }
    // Submitted once but not seen accepted: stay in that chat, say so, and keep the recording
    // offered — sending again could hand it over twice.
    if (out.result === 'unconfirmed') {
      host.notify({ kind: 'warning', message: t('sendUnconfirmed') })
      setBusy(false)
      return
    }
    // Every other outcome submitted nothing. If it already left for a new chat, come back so
    // the saved recording, the model it would go to, and Copy are in front again.
    if (out.result !== 'unavailable' && out.result !== 'no-owner' && out.result !== 'empty') host.navigate(PATH)
    const message = {
      'wrong-agent': () => t('sendWrongAgent', agent),
      'model-changed': () => t('sendModelChanged', out.model || t('transferUnknownModel')),
      unavailable: () => t('sendUnavailable'),
      'no-owner': () => t('sendUnavailable')
    }[out.result]
    host.notify({ kind: 'warning', message: message ? message() : t('sendFailed') })
    setBusy(false)
  }
  const copy = () => {
    if (!savedVisible(host, saved)) return
    return ctx.os
      .writeClipboard(saved.learn)
      .then(ok => ok && host.notify({ kind: 'info', message: t('copied') }))
  }
  return jsxs('div', {
    'data-teach-state': 'saved',
    style: { ...card, display: 'flex', flexDirection: 'column', gap: 8 },
    children: [
      jsx('div', { className: 'font-medium', children: t('savedTitle', saved.steps) }),
      jsx('p', { className: 'text-sm', style: { ...muted, wordBreak: 'break-all' }, children: t('savedAt', saved.path) }),
      jsxs('div', {
        'data-teach-transfer': true,
        style: { ...card, background: 'var(--ui-bg-quaternary)' },
        children: [
          jsx('div', { className: 'font-medium', children: t('transferTitle') }),
          jsx('p', { className: 'text-sm', children: t('transferBody', model || t('transferUnknownModel')) })
        ]
      }),
      jsxs('div', {
        style: row,
        children: [
          typeof host.composer?.submitConfirmed === 'function'
            ? jsx(Button, { disabled: busy, onClick: teach, children: busy ? t('sending') : t('teach') })
            : jsx('p', { className: 'text-sm', children: t('sendUnavailable') }),
          jsx(Button, { variant: 'secondary', onClick: copy, children: t('copy') }),
          jsx(Button, { variant: 'ghost', onClick: onDone, children: t('notNow') })
        ]
      })
    ]
  })
}

function RecordingStrip({ label }) {
  const t = usePluginI18n(ID)
  return jsxs('button', {
    type: 'button',
    'data-teach-chip': true,
    onClick: () => host.navigate(PATH),
    className: 'text-xs',
    style: { ...row, gap: 6, border: 0, background: 'transparent', color: 'inherit', cursor: 'pointer', padding: '2px 4px' },
    children: [jsx('span', { style: recordingDot }), jsx('span', { children: label }), jsx('span', { style: muted, children: t('nav') })]
  })
}

function TeachPage({ ctx }) {
  const t = usePluginI18n(ID)
  const status = useValue($teach)
  const savedValue = useValue($saved)
  const gen = useValue($route)
  // Re-render when the focused agent changes so a saved card for another agent leaves at once.
  useValue(host.state?.focusedSessionOwner ?? $route)
  const saved = savedVisible(host, savedValue) ? savedValue : null
  const setSaved = value => $saved.set(value)
  // What this page learned about the agent in front, tagged with the generation it was read in:
  // nothing read for an earlier agent is shown for the next one.
  const [probe, setProbe] = useState({ gen: -1, backendOff: false, compatible: null })
  const current = probe.gen === gen ? probe : { gen, backendOff: false, compatible: null }
  const { backendOff, compatible } = current

  const refresh = useCallback(() => {
    const asked = routeGeneration()
    return ctx
      .rest('/status')
      .then(res => {
        if (asked !== routeGeneration()) return
        setProbe({ gen: asked, backendOff: false, compatible: isNewerStatus(null, res) })
        applyStatus(res)
      })
      .catch(() => asked === routeGeneration() && setProbe({ gen: asked, backendOff: true, compatible: null }))
  }, [ctx])

  useEffect(() => {
    void refresh()
    return ctx.setInterval(() => void refresh(), POLL_MS)
  }, [ctx, refresh, gen])

  let body
  if (backendOff) {
    body = jsx('p', { 'data-teach-state': 'backend-off', className: 'text-sm', style: card, children: t('backendOff') })
  } else if (saved) {
    body = jsx(Saved, { t, ctx, saved, onDone: () => setSaved(null) })
  } else if (compatible === null) {
    body = null
  } else if (!compatible) {
    body = jsx('p', { 'data-teach-state': 'update-required', style: card, children: t('updateRecorder') })
  } else if (status.state === 'starting' || status.state === 'recording' || status.state === 'stopping') {
    // Keyed by recording: a new recording never inherits the old one's pending buttons.
    body = jsx(Recording, { t, ctx, status, onChange: applyStatus }, `${gen}:${status.id}`)
  } else if (status.state === 'preview') {
    // Keyed by recording: Hide ticks name step indexes of THIS recording and must not carry
    // over to another one that replaced it (they would hide the wrong fields, or none).
    body = jsx(Preview, {
      t,
      ctx,
      status,
      onChange: applyStatus,
      onSaved: res => {
        setSaved(res)
        void refresh()
      }
    }, `${gen}:${status.id}`)
  } else if (status.elsewhere) {
    // Another profile holds the recorder: nothing of its recording is shown or reachable from here.
    body = jsx('p', { 'data-teach-state': 'elsewhere', className: 'text-sm', style: card, children: t('elsewhere') })
  } else {
    // Keyed by route: a switch never keeps the previous agent's tab list or pick on screen.
    body = jsx(TabPicker, { t, ctx, onStarted: applyStatus, gen }, `tabs:${gen}`)
  }

  return jsx('div', {
    className: 'h-full overflow-auto',
    children: jsxs('div', {
      style: { maxWidth: 720, margin: '0 auto', padding: 24, display: 'flex', flexDirection: 'column', gap: 16 },
      children: [
        jsxs('div', {
          children: [
            jsx('h1', { className: 'text-lg font-semibold', children: t('title') }),
            jsx('p', { className: 'text-sm', style: muted, children: t('intro') })
          ]
        }),
        body
      ]
    })
  })
}

export default {
  id: ID,
  name: 'Teach a task',
  register(ctx) {
    ctx.i18n.register(LOCALES)
    const t = (key, ...args) => ctx.i18n.t(key, ...args)

    ctx.registerMany([
      { id: 'page', area: ROUTES_AREA, data: { path: PATH }, render: () => jsx(TeachPage, { ctx }) },
      { id: 'nav', area: SIDEBAR_NAV_AREA, data: { path: PATH, label: t('nav'), codicon: 'record' } },
      {
        id: 'open',
        area: PALETTE_AREA,
        data: { id: 'workflow-record.open', label: t('paletteOpen'), keywords: ['record', 'teach', 'learn', 'browser'], run: () => host.navigate(PATH) }
      }
    ])

    // While a tab is being recorded, an indicator stays up outside the Teach page so the
    // recording never runs out of sight: under every chat composer (both shells) and in the
    // classic titlebar. It names the tab and opens the Teach page.
    // Keyed by recording id and tab title: when one recording replaces another (a discard and a new
    // start between two polls), the indicator is rebuilt so it never names the old tab.
    let disposeChip = null
    let chipKey = ''
    const syncChip = value => {
      const recording = value.state === 'starting' || value.state === 'recording' || value.state === 'stopping'
      const key = recording ? `${value.id || ''}\n${value.tab?.title || ''}` : ''
      if (key === chipKey) return
      disposeChip?.()
      disposeChip = null
      chipKey = key
      if (recording) {
        const label = `${t('recordingLabel')}: ${value.tab?.title || t('untitled')}`
        disposeChip = ctx.registerMany([
          {
            id: 'recording-composer',
            area: COMPOSER_AREAS.underside,
            render: () => jsx(RecordingStrip, { label })
          },
          {
            id: 'recording',
            area: TITLEBAR_AREAS.right,
            data: {
              id: 'workflow-record.recording',
              label,
              icon: jsx('span', { style: recordingDot }),
              active: true,
              onSelect: () => host.navigate(PATH)
            }
          }
        ])
      }
    }
    ctx.onDispose($teach.subscribe(syncChip))
    ctx.onDispose(() => disposeChip?.())

    // Keep the indicator honest when the Teach page is closed: poll only while a recording exists.
    ctx.setInterval(() => {
      if (!ACTIVE.has($teach.get().state)) return
      void refreshStatus(ctx)
    }, POLL_MS)
    // A profile or connection switch re-reads the recorder as the new agent sees it at once, so the
    // page and indicator never keep showing (or acting on) another profile's recording.
    let lastRoute = routeKey(host)
    for (const source of [host.state?.focusedSessionOwner, host.state?.profile, host.state?.connectionId]) {
      if (typeof source?.listen !== 'function') continue
      ctx.onDispose(
        source.listen(() => {
          const next = routeKey(host)
          if (next === lastRoute) return
          lastRoute = next
          noteRouteChange()
          void refreshStatus(ctx)
        })
      )
    }
    void refreshStatus(ctx)
  }
}
