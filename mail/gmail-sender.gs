// LeadScout sign-up mail. Runs inside YOUR Gmail account (script.google.com) and sends the codes from your address.
// 1. Paste this whole file into a new project.
// 2. Project Settings > Script properties > add  SECRET  with a long random value (the same as MAIL_WEBHOOK_SECRET).
// 3. Deploy > New deployment > Web app. Execute as: Me. Who has access: Anyone. Copy the /exec address.
function doPost(e) {
  var out = function (data) {
    return ContentService.createTextOutput(JSON.stringify(data)).setMimeType(ContentService.MimeType.JSON);
  };
  try {
    var d = JSON.parse(e.postData.contents);
    var secret = PropertiesService.getScriptProperties().getProperty('SECRET');
    if (!secret || d.secret !== secret) return out({ok: false, error: 'wrong secret'});
    MailApp.sendEmail({to: d.to, subject: d.subject, body: d.text, name: 'LeadScout'});
    return out({ok: true});
  } catch (err) {
    return out({ok: false, error: String(err)});
  }
}
