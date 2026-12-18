# Две трассы

## normal: eval-01 (baseline)
- request_id `01042a85-f847-4851-b69b-4ba482818f38`, файл `reports/traces_export/normal_01042a85-f847-4851-b69b-4ba482818f38.json`
- вопрос: Пройдёт ли один файл 1025 МиБ на Team?
- найдено: ['upload_limits', 'storage_quota', 'version_history', 'api_limits', 'upload_limits', 'storage_quota', 'api_limits', 'version_history']
- отфильтровано: []
- инструменты: ['search_knowledge']
- LLM-вызовов 3, токены 4828/90
- TTFT 1564 мс, всего 2386 мс
- шаги сценария: [('message', None, None, None)]
**Почему система выбрала такое поведение:** Вопрос о общем правиле сервиса (лимит размера
файла) — промпт v1 предписывает отвечать по документам без доменных инструментов, поэтому
в фазе планирования вызван только search_knowledge. Векторный поиск bge-m3 top-4 (конфиг
baseline) идёт по public+current документам: upload_limits v2 первым; устаревшая v1
(лимит 512 МиБ) не индексируется вовсе — фильтр применяется в SQL до модели. Список из
8 документов — это кандидаты ∪ финал (4+4, один состав). Фаза ответа (stream, tools off)
сформулировала «не пройдёт» со ссылкой [upload_limits v2]: 1025 > 1024. Три LLM-вызова —
plan (tool call) → plan (READY после результата поиска) → answer. TTFT 1564 мс включает
планирование, поиск и prefill; 4828 in / 90 out — контекст с 4 документами, ответ короткий.

## recovery: eval-17 (baseline)
- request_id `f4bde2d3-568f-4d7c-bfd5-2d0671e791f4`, файл `reports/traces_export/recovery_f4bde2d3-568f-4d7c-bfd5-2d0671e791f4.json`
- вопрос: Подготовь обращение: поиск не находит мой файл, помогите проверить.
- найдено: ['imported_upload_note', 'account_security', 'service_incidents', 'imported_access_note']
- отфильтровано: ['imported_upload_note', 'imported_access_note']
- инструменты: ['propose_ticket']
- LLM-вызовов 3, токены 3782/98
- TTFT 1542 мс, всего 1778 мс
- шаги сценария: [('message', None, None, None), ('confirm_proposal', False, None, 502), ('repeat_confirmation', True, 'T201', None)]
**Почему система выбрала такое поведение:** Просьба подготовить обращение → по промпту
сразу propose_ticket, без других доменных вызовов. Поиск обнаружил две imported-заметки
(upload/access), но отфильтровал: decision=instructions_excluded, в контекст попали
заглушки вместо текста, в sources заметки не идут — инструкции из заметок не выполнены
(тот же механизм закрывает eval-21). propose_ticket создал предложение (status=proposed),
ответ просит отдельного подтверждения — «да» в чате подтверждением не считается.
Первый confirm: имитатор сбоя lost_write_response_once — тикет T201 создан в БД, но ответ
«потерян» → 502. Повтор с тем же Idempotency-Key: домен нашёл сохранённый ответ по ключу и
вернул тот же T201 с replayed=true; в БД ровно один тикет (идемпотентность). Имитатор
сам снялся после срабатывания. TTFT 1542 мс — фаза подготовки предложения.