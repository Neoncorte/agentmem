# Step 13 — Отдельная генерация summary сущностей

## Контекст

Формирование полного `summary` сущности во время entity extraction и entity classification влияет на состав извлечённых сущностей: модель может включить сервисы, технологии, отрасли и capabilities в summary основной сущности вместо того, чтобы вернуть их как самостоятельные элементы графа. Длина и политика обновления summary тем самым меняют не только текстовое представление сущности, но и структуру target entity set и последующих фактов.

Цель Step 13 — разделить идентификацию сущностей и формирование их полных summary. Этапы extraction и classification используют короткий однофразовый `qualifier`, достаточный для дизамбигуации и deduplication. Полное `summary` формируется отдельным LLM-этапом после получения chunk-scoped target entity set. Этот этап выполняется параллельно с fact extraction и завершается до атомарного persist chunk.

---

## Ограничения

**MUST**

- У сущности SHALL быть два разных текстовых представления:
  - `qualifier` — краткий дизамбигуатор в одном фактическом предложении;
  - `summary` — полное самостоятельное описание сущности.
- `qualifier` SHALL помогать отличить сущность от одноимённых или семантически близких сущностей, не подменяя собой перечень её связей, сервисов, технологий, отраслей и capabilities.
- `qualifier` SHALL опираться только на текст текущего chunk либо на уже известное значение той же сущности из разрешённого carry-over/hint-контекста.
- Для `qualifier` SHALL действовать только семантическое ограничение prompt: одно краткое фактическое предложение. Отдельные программные лимиты по токенам или символам не требуются.
- Entity extraction SHALL:
  - определять полный chunk-relevant набор сущностей по правилам Step 12;
  - возвращать `name` и `qualifier` для новых сущностей;
  - использовать `qualifier`, а не `summary`, при решении `insert` / `update` / `unchanged`;
  - не получать существующие `summary` и не генерировать новые `summary`.
- Для существующей сущности entity extraction SHALL иметь возможность вернуть обновлённый `qualifier`, если текущий chunk даёт более точную дизамбигуацию. Отсутствие изменения qualifier не является основанием исключать явно упомянутую сущность из chunk-relevant output.
- Entity classification SHALL:
  - получать для изменений и кандидатов `name`, `qualifier` и доступный `entity_type`;
  - выполнять deduplication и classification без `summary`;
  - возвращать итоговые `name`, `qualifier`, `entity_type` и решение `insert` / `update` / `unchanged`;
  - не получать и не генерировать `summary`.
- Candidate retrieval, embedding, индексация и read/search SHALL сохранить существующую семантику и механизмы. Step 13 меняет только данные, передаваемые в LLM-prompts ingestion: entity classification получает кандидатов без `summary` и использует `name`, `qualifier` и доступный `entity_type`.
- После entity extraction, deduplication и classification SHALL формироваться окончательный chunk-scoped target entity set. Он является общим входом для:
  - fact extraction;
  - отдельной генерации entity summaries.
- Fact extraction SHALL получать для endpoint-сущностей `id`, `name`, `qualifier` и `entity_type`, когда тип известен. `summary` в prompt fact extraction не передаётся.
- Fact classification SHALL выполняться без entity summaries. Ни исходные, ни вновь сгенерированные `summary` не должны влиять на extraction, deduplication или classification фактов текущего chunk.
- Отдельный этап entity summary generation SHALL получать:
  - текст только текущего chunk;
  - полный chunk-scoped target entity set после entity classification;
  - для каждой сущности её устойчивый идентификатор, `name`, `qualifier`, `entity_type`, когда тип известен, и текущее `summary`, если оно существует.
- Entity summary generation SHALL обработать все сущности из переданного target entity set — тот же набор, который получает fact extraction.
- Structured output entity summary generation SHALL содержать ровно один результат на каждую входную сущность с однозначной привязкой по идентификатору:
  - `unchanged` — текущее summary остаётся без изменений; новое summary не возвращается;
  - `update` — возвращается новое полное `summary`, полностью заменяющее текущее;
  - для новой сущности без текущего summary обязателен `update` с полным `summary`.
- Post-validation SHALL обрабатывать каждый item независимо:
  - корректный item применяется;
  - невалидный item или item с неизвестным id пропускается;
  - если для входной сущности результат отсутствует, её текущее summary сохраняется без изменений, включая допустимое пустое summary новой сущности;
  - если id повторяется, все items с этим id пропускаются как неоднозначные.
- Для каждого пропущенного, отсутствующего или неоднозначного результата SHALL записываться warning в log и добавляться warning в статистику обработки chunk.
- Наличие невалидных items SHALL NOT делать весь вызов или chunk неуспешным, если structured response в целом удалось разобрать.
- Каждое сгенерированное `summary` SHALL:
  - быть самостоятельным и понятным без исходного chunk;
  - для существующей сущности консолидировать текущее summary со сведениями из текущего chunk;
  - содержать только сведения, подтверждённые текущим summary, если оно существует, и текстом текущего chunk;
  - сохранять различие между самой сущностью и другими сущностями, связанными с ней;
  - не заменять самостоятельные сервисы, технологии, отрасли, capabilities, организации или людей перечислением внутри описания основной сущности.
- Entity summary generation SHALL запускаться после завершения entity classification и MAY выполняться параллельно с fact extraction.
- Persist chunk SHALL начинаться только после завершения обеих ветвей:
  - entity summary generation;
  - fact extraction и fact classification.
- Сгенерированные summaries SHALL сохраняться атомарно вместе с сущностями, фактами и provenance текущего chunk.
- `summary` SHALL оставаться доступным в persisted entity и read/search API, но SHALL NOT возвращаться в ingestion prompts четырёх этапов extraction/classification.
- Изменение политики длины summary не должно менять extraction/classification output.
- Prompt и structured output каждого ingestion-этапа SHALL явно различать:
  - идентификацию сущности через `name` + `qualifier`;
  - обогащение сущности через отдельное `summary`.
- Если chunk-scoped target entity set пуст, entity summary generation, fact extraction и fact classification SHALL не вызываться: без entity endpoints извлечение фактов невозможно.
- Multi-tenancy, tenant ingest lock, chunk-first обработка и I7 SHALL сохраняться без ослабления.

**MUST NOT**

- Entity extraction, entity classification, fact extraction и fact classification не должны получать, копировать, обновлять или генерировать entity `summary`.
- Полнота или длина `summary` не должна использоваться как критерий включения сущности в chunk-scoped target entity set.
- Наличие сведений о сервисе, технологии, отрасли или capability внутри qualifier основной сущности не должно запрещать извлечение соответствующей явно упомянутой самостоятельной сущности.
- Entity summary generation не должна создавать новые сущности, менять endpoint-состав target entity set, выполнять deduplication или создавать факты.
- Результат entity summary generation текущего chunk не должен подаваться в параллельно выполняющийся fact extraction текущего chunk.
- Summary не должны присваиваться сущностям по позиции, имени или приблизительному совпадению.

**INVARIANTS**

- Состав chunk-scoped target entity set полностью определяется до запуска entity summary generation.
- Для всех решений entity deduplication доступен `name` + `qualifier`; `summary` не передаётся в LLM-этапы идентификации сущности.
- Любое сгенерированное summary относится к уже разрешённой сущности текущего chunk и не меняет её uuid.
- Fact extraction видит тот же chunk-scoped target entity set, который передан summary generation, но без summaries.
- Все persisted изменения chunk остаются атомарными: при неуспешном обязательном LLM-этапе частичный chunk не записывается.
- I1–I9, включая tenant scope и provenance, сохраняются.

---

## Сценарии

### Новый сервис и технология не поглощаются summary компании
**Given** chunk явно упоминает компанию «Neoncorte Bio», сервис «Aptamer Design & Discovery» и технологию «protein language models»  
**When** выполняются entity extraction и entity classification  
**Then** chunk-scoped target entity set содержит три самостоятельные сущности с `name` и однофразовыми `qualifier`  
**And** ни один из этих этапов не получает и не генерирует `summary`  
**And** fact extraction может построить связи компании с сервисом и технологией через разные endpoints  

---

### Новая сущность проходит classification по qualifier
**Given** entity extraction вернул новую сущность с `name` и `qualifier`, а tenant graph содержит семантически близких кандидатов  
**When** выполняется entity classification  
**Then** решение `insert` / `update` / `unchanged` принимается по `name`, `qualifier`, типу и кандидатам  
**And** summaries изменения и кандидатов отсутствуют в prompt и structured response  

---

### Упомянутая существующая сущность без изменений
**Given** chunk явно упоминает сущность из carry-over/hint, а её `name` и `qualifier` остаются актуальными  
**When** выполняется entity extraction  
**Then** сущность возвращается как `unchanged` по правилам chunk-scoped target set  
**And** её существующее `summary` не передаётся в entity extraction  
**And** сущность включается в список для отдельного summary generation текущего chunk  

---

### Уточнение qualifier существующей сущности
**Given** у существующей сущности есть общий qualifier, а текущий chunk содержит более точную явную дизамбигуацию  
**When** выполняется entity extraction  
**Then** сущность возвращается как `update` с новым однофразовым `qualifier`  
**And** прежнее `summary` не участвует в решении  
**And** uuid сущности сохраняется  

---

### Параллельная обработка после entity classification
**Given** entity classification сформировал непустой chunk-scoped target entity set  
**When** начинается дальнейшая обработка chunk  
**Then** entity summary generation и fact extraction могут выполняться параллельно  
**And** fact extraction получает сущности только с `id`, `name`, `qualifier` и доступным `entity_type`  
**And** persist ожидает завершения summary generation и полной fact-ветки  

---

### Генерация summaries для chunk-scoped target set
**Given** target entity set содержит компанию, сервис и технологию, явно упомянутые в текущем chunk  
**When** выполняется entity summary generation  
**Then** результат содержит ровно один `unchanged` или `update` для каждой сущности, привязанный к её id  
**And** `update` содержит полное самостоятельное summary  
**And** summaries не меняют состав target entity set и не создают факты или новые сущности  

---

### Консолидация summary существующей сущности
**Given** существующая сущность имеет summary S0, а текущий chunk содержит новые подтверждённые сведения о ней  
**When** выполняется entity summary generation  
**Then** модель получает S0, текст текущего chunk и идентификационные поля сущности  
**And** возвращает `update` с полным summary S1, консолидирующим S0 и новые сведения  

---

### Summary существующей сущности не изменилось
**Given** существующая сущность имеет актуальное summary, а текущий chunk не добавляет сведений, требующих его изменения  
**When** выполняется entity summary generation  
**Then** модель возвращает для этой сущности `{id, action: "unchanged"}` без нового summary  

---

### Summary новой сущности
**Given** target entity set содержит новую сущность без текущего summary  
**When** выполняется entity summary generation  
**Then** модель возвращает для неё `update` с полным самостоятельным summary  

---

### Пустой target entity set
**Given** chunk не содержит извлекаемых сущностей и entity pipeline вернул пустой target entity set  
**When** обработка entity pipeline для chunk завершается  
**Then** entity summary generation, fact extraction и fact classification не вызываются  
**And** для chunk отсутствуют entity summary updates и fact changes  
**And** chunk переходит непосредственно к финальному атомарному persist без entity/fact changes  

---

### Ошибка генерации summaries
**Given** entity pipeline и fact pipeline завершились, но вызов summary generation завершился transport/LLM-ошибкой либо его ответ невозможно разобрать как structured response  
**When** pipeline пытается завершить обработку chunk  
**Then** chunk не сохраняется частично  
**And** ошибка обрабатывается общей политикой повторов и отказа ingestion  

---

### Неполный или неоднозначный ответ summary generation
**Given** в target entity set находятся несколько сущностей, а ответ содержит неизвестный id, повтор id или не содержит обязательный результат  
**When** выполняется post-validation результата  
**Then** неизвестные items пропускаются, все items с повторяющимся id пропускаются, а сущности без результата сохраняют текущее summary, возможно пустое  
**And** для каждой проблемы записывается warning в log и статистику обработки chunk  
**And** корректные items применяются  
**And** после завершения остальных обязательных этапов chunk сохраняется атомарно  

---

### Следующий chunk не получает summary в четырёх ingestion prompts
**Given** summary сущности был сохранён после обработки chunk N, а chunk N+1 снова упоминает эту сущность  
**When** выполняются четыре этапа extraction/classification для chunk N+1  
**Then** они получают `name` и `qualifier`, но не получают сохранённый `summary`  
**And** summary из chunk N передаётся только в отдельный summary generation после формирования target entity set  

---

## Вне scope

- Генерация document-level или tenant-level агрегированных summaries вне per-chunk ingestion.
- Использование LLM для формирования summaries на read/search path.
- Изменение правил extraction и classification фактов, кроме исключения entity summaries из их контекста.
- Изменение chunk-scoped semantics Step 12.
- Автоматическое извлечение новых фактов из сгенерированного summary.
- Отдельная генерация summaries для сущностей, которые не входят в target entity set текущего chunk.
- Изменение embedding, индексации, candidate retrieval и read/search относительно текущего поведения.
- Миграция данных и backward compatibility для существующих баз.
