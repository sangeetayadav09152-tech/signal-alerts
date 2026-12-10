# signal-alerts

Har ghante Gold, forex aur crypto ka signal check karta hai aur Telegram pe BUY / SELL alert bhejta hai.
Ye sirf ek idea hai, koi guarantee nahi. Pehle demo account mein hi use karo.

## Setup (phone ke browser mein)

1. Telegram mein **@BotFather** kholo, `/newbot` bhejo, naam aur username do. Wo ek **token** dega.
2. Apne naye bot ko kholo aur ek message bhejo (jaise "hi").
3. Browser mein ye kholo (TOKEN ki jagah apna token): `https://api.telegram.org/botTOKEN/getUpdates`
   Usme `"chat":{"id":` ke baad ka number tumhara **chat id** hai.
4. GitHub pe is repo mein jao: **Settings > Secrets and variables > Actions > New repository secret**.
   Do secret banao: `TELEGRAM_TOKEN` (token) aur `TELEGRAM_CHAT_ID` (chat id).
5. **Actions** tab mein `signal-bot` kholo aur **Run workflow** dabao. Test message aana chahiye.

Token kisi ko mat dikhana, chat mein bhi nahi. Wo sirf GitHub Secrets mein rakhna.

## Note

Gold ka price Yahoo ke futures ka hai, XM ke price se thoda alag ho sakta hai. Isliye alert mein SL aur target **doori** ke roop mein hain.
