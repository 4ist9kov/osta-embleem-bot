# Osta Embleem Bot

Telegram-бот для мониторинга пяти продавцов Osta.ee.

Ищет только активные объявления, где в названии есть `embleem` без учета регистра.

Продавцы:
- erika2904
- poiss123
- Roobik
- Teadjamees
- Moment7

GitHub Actions запускает проверку примерно каждые 5 минут.

Osta.ee блокирует прямые HTTP-запросы с GitHub Actions кодом 403, поэтому бот получает публичные страницы через Jina Reader. Если Reader или Osta.ee недоступны, бот не считает товары новыми и завершает запуск с ошибкой.

Нужны GitHub Secrets:
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHAT_ID`
