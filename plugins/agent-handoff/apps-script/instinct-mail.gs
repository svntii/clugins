// Sends Agent Queue cards from your Gmail to your Instinct inbox.
// Deploy as a web app (Execute as: Me, Who has access: Anyone) and set two
// Script properties: SECRET (a long random string, the same as the Worker's
// GMAIL_SCRIPT_SECRET) and INSTINCT_ADDRESS (your Instinct inbox).
// It only ever mails INSTINCT_ADDRESS; callers can't choose the recipient.
// MailApp needs only permission to send mail as you, not to read your mailbox.
function doPost(e) {
  const props = PropertiesService.getScriptProperties();
  const data = JSON.parse((e.postData && e.postData.contents) || '{}');
  if (!data.secret || data.secret !== props.getProperty('SECRET')) {
    return ContentService.createTextOutput('forbidden');
  }
  const subject = String(data.subject || '').replace(/[\r\n]+/g, ' ').slice(0, 200);
  const body = String(data.body || '').slice(0, 20000);
  MailApp.sendEmail(props.getProperty('INSTINCT_ADDRESS'), subject, body);
  return ContentService.createTextOutput('sent');
}
