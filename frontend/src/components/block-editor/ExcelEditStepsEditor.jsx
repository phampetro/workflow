import React, { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Plus, Trash2, ArrowUp, ArrowDown, GripVertical } from 'lucide-react'
import { Input, Button, Space, Tag, Divider, Select, Switch, Alert, Row, Col } from 'antd'

// Kiểu so khớp của bước lọc — khớp MATCHES ở backend/services/excel_edit.py.
const MATCH_TYPES = ['contains', 'exact', 'starts', 'ends', 'empty', 'not_empty', 'gt', 'lt', 'between', 'regex']
const NO_TEXT_MATCHES = ['empty', 'not_empty']                 // không cần ô "Nội dung"
const NUMERIC_MATCHES = ['gt', 'lt', 'between']                // so sánh số: không có công tắc hoa/thường
const TEXT_MATCHES = ['contains', 'exact', 'starts', 'ends', 'regex']   // có công tắc hoa/thường
const MATCH_LABEL_KEY = {
  contains: 'excelEditMatchContains', exact: 'excelEditMatchExact', starts: 'excelEditMatchStarts',
  ends: 'excelEditMatchEnds', empty: 'excelEditMatchEmpty', not_empty: 'excelEditMatchNotEmpty',
  gt: 'excelEditMatchGt', lt: 'excelEditMatchLt', between: 'excelEditMatchBetween', regex: 'excelEditMatchRegex',
}

const labelStyle = { fontSize: 12, color: 'var(--text-secondary)', marginBottom: 4 }
const hintStyle = { fontSize: 12, color: 'var(--text-secondary)', marginTop: 4 }

function Field({ label, children, hint, style }) {
  return (
    <div style={style}>
      <div style={labelStyle}>{label}</div>
      {children}
      {hint && <div style={hintStyle}>{hint}</div>}
    </div>
  )
}

/** Danh sách bước có THỨ TỰ của khối "Xử lý Excel". */
export default function ExcelEditStepsEditor({ steps, setSteps }) {
  const { t } = useTranslation()
  const tb = (key, opts) => t(`blockEditor.${key}`, opts)
  // Đổi loại bước thì tạo object mới sạch — không giữ field của loại cũ (tránh dữ liệu rác lẫn vào)
  const newExcelEditStep = (op) => {
    switch (op) {
      case 'filter': return { op, column: '', mode: 'keep', match: 'contains', text: '', caseSensitive: false }
      case 'delete_cols': return { op, cols: '' }
      case 'delete_blank': return { op }
      case 'dedupe': return { op, cols: '', keep: 'first' }
      case 'sort': return { op, column: '', order: 'asc', kind: 'auto' }
      case 'clean': return { op, cols: '', trim: true, case: '', find: '', replace: '' }
      case 'add_col': return { op, value: '', header: '', at: '' }
      default: return { op: 'delete_rows', rows: '' }
    }
  }
  const updateExcelEditStep = (idx, patch) =>
    setSteps(prev => prev.map((s, i) => i === idx ? { ...s, ...patch } : s))
  const changeExcelEditOp = (idx, op) =>
    setSteps(prev => prev.map((s, i) => i === idx ? newExcelEditStep(op) : s))
  const removeExcelEditStep = (idx) =>
    setSteps(prev => prev.filter((_, i) => i !== idx))
  const moveExcelEditStep = (idx, dir) =>
    setSteps(prev => {
      const j = idx + dir
      if (j < 0 || j >= prev.length) return prev
      const next = [...prev]
      ;[next[idx], next[j]] = [next[j], next[idx]]
      return next
    })

  // Kéo thả đổi vị trí: thẻ chỉ draggable khi đang GIỮ tay nắm (armedIdx) — để cả thẻ
  // draggable thì bôi đen chữ trong ô nhập bị trình duyệt hiểu thành kéo thẻ (cùng cách
  // với danh sách lệnh Telegram Listener). Nút mũi tên vẫn giữ cho người dùng bàn phím.
  const [armedIdx, setArmedIdx] = useState(null)
  const [overIdx, setOverIdx] = useState(null)
  const dragFrom = useRef(null)
  const moveStepTo = (from, to) =>
    setSteps(prev => {
      if (from === to || from < 0 || to < 0 || from >= prev.length || to >= prev.length) return prev
      const next = [...prev]
      const [item] = next.splice(from, 1)
      next.splice(to, 0, item)
      return next
    })
  const endDrag = () => { dragFrom.current = null; setArmedIdx(null); setOverIdx(null) }

  const OP_OPTIONS = [
    { value: 'delete_rows', label: tb('excelEditOpDeleteRows') },
    { value: 'filter', label: tb('excelEditOpFilter') },
    { value: 'delete_cols', label: tb('excelEditOpDeleteCols') },
    { value: 'delete_blank', label: tb('excelEditOpDeleteBlank') },
    { value: 'dedupe', label: tb('excelEditOpDedupe') },
    { value: 'sort', label: tb('excelEditOpSort') },
    { value: 'clean', label: tb('excelEditOpClean') },
    { value: 'add_col', label: tb('excelEditOpAddCol') },
  ]

  const renderFilter = (s, idx) => {
    const match = MATCH_TYPES.includes(s.match) ? s.match : 'contains'   // bước cũ chưa có match = contains
    const needsText = !NO_TEXT_MATCHES.includes(match)
    const hint = NUMERIC_MATCHES.includes(match)
      ? tb(match === 'between' ? 'excelEditHintBetween' : 'excelEditHintNumber')
      : match === 'regex' ? tb('excelEditHintRegex') : tb('excelEditFilterTextHint')
    return (
      <>
        <Row gutter={8}>
          <Col span={6}>
            <Field label={tb('excelEditFilterColumn')}>
              <Input
                aria-label={tb('excelEditFilterColumn')}
                placeholder={tb('excelEditFilterColumnPlaceholder')}
                value={s.column}
                onChange={(e) => updateExcelEditStep(idx, { column: e.target.value })}
              />
            </Field>
          </Col>
          <Col span={8}>
            <Field label={tb('excelEditFilterMode')}>
              <Select
                style={{ width: '100%' }}
                value={s.mode || 'keep'}
                aria-label={tb('excelEditFilterMode')}
                onChange={(v) => updateExcelEditStep(idx, { mode: v })}
                options={[
                  { value: 'keep', label: tb('excelEditModeKeepRows') },
                  { value: 'remove', label: tb('excelEditModeRemoveRows') },
                ]}
              />
            </Field>
          </Col>
          <Col span={10}>
            <Field label={tb('excelEditFilterMatch')}>
              <Select
                style={{ width: '100%' }}
                value={match}
                aria-label={tb('excelEditFilterMatch')}
                onChange={(v) => updateExcelEditStep(idx, { match: v })}
                options={MATCH_TYPES.map(m => ({ value: m, label: tb(MATCH_LABEL_KEY[m]) }))}
              />
            </Field>
          </Col>
        </Row>
        {needsText && (
          <Field label={tb('excelEditFilterText')} hint={hint} style={{ marginTop: 8 }}>
            <Input
              aria-label={tb('excelEditFilterText')}
              placeholder={`${tb('excelEditFilterTextPlaceholder')} {{ten_bien}}`}
              value={s.text}
              onChange={(e) => updateExcelEditStep(idx, { text: e.target.value })}
            />
          </Field>
        )}
        {TEXT_MATCHES.includes(match) && (
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 8 }}>
            <Switch size="small" checked={!!s.caseSensitive} onChange={(v) => updateExcelEditStep(idx, { caseSensitive: v })} />
            <span className="text-secondary text-sm">{tb('excelEditCaseSensitive')}</span>
          </div>
        )}
      </>
    )
  }

  const renderBody = (s, idx) => {
    switch (s.op) {
      case 'delete_rows':
        return (
          <Field label={tb('excelEditRowsLabel')}>
            <Input
              aria-label={tb('excelEditRowsLabel')}
              placeholder={tb('excelEditRowsPlaceholder')}
              value={s.rows}
              onChange={(e) => updateExcelEditStep(idx, { rows: e.target.value })}
            />
          </Field>
        )
      case 'delete_cols':
        return (
          <Field label={tb('excelEditColsLabel')}>
            <Input
              aria-label={tb('excelEditColsLabel')}
              placeholder={tb('excelEditColsPlaceholder')}
              value={s.cols}
              onChange={(e) => updateExcelEditStep(idx, { cols: e.target.value })}
            />
          </Field>
        )
      case 'filter':
        return renderFilter(s, idx)
      case 'delete_blank':
        return <div style={{ ...hintStyle, marginTop: 0 }}>{tb('excelEditBlankHint')}</div>
      case 'dedupe':
        return (
          <>
            <Row gutter={8}>
              <Col span={14}>
                <Field label={tb('excelEditDedupeCols')}>
                  <Input
                    aria-label={tb('excelEditDedupeCols')}
                    placeholder={tb('excelEditDedupeColsPlaceholder')}
                    value={s.cols}
                    onChange={(e) => updateExcelEditStep(idx, { cols: e.target.value })}
                  />
                </Field>
              </Col>
              <Col span={10}>
                <Field label={tb('excelEditDedupeKeep')}>
                  <Select
                    style={{ width: '100%' }}
                    value={s.keep === 'last' ? 'last' : 'first'}
                    aria-label={tb('excelEditDedupeKeep')}
                    onChange={(v) => updateExcelEditStep(idx, { keep: v })}
                    options={[
                      { value: 'first', label: tb('excelEditKeepFirst') },
                      { value: 'last', label: tb('excelEditKeepLast') },
                    ]}
                  />
                </Field>
              </Col>
            </Row>
            <div style={hintStyle}>{tb('excelEditDedupeHint')}</div>
          </>
        )
      case 'sort':
        return (
          <>
            <Row gutter={8}>
              <Col span={6}>
                <Field label={tb('excelEditFilterColumn')}>
                  <Input
                    aria-label={tb('excelEditFilterColumn')}
                    placeholder={tb('excelEditFilterColumnPlaceholder')}
                    value={s.column}
                    onChange={(e) => updateExcelEditStep(idx, { column: e.target.value })}
                  />
                </Field>
              </Col>
              <Col span={9}>
                <Field label={tb('excelEditSortOrder')}>
                  <Select
                    style={{ width: '100%' }}
                    value={s.order === 'desc' ? 'desc' : 'asc'}
                    aria-label={tb('excelEditSortOrder')}
                    onChange={(v) => updateExcelEditStep(idx, { order: v })}
                    options={[
                      { value: 'asc', label: tb('excelEditSortAsc') },
                      { value: 'desc', label: tb('excelEditSortDesc') },
                    ]}
                  />
                </Field>
              </Col>
              <Col span={9}>
                <Field label={tb('excelEditSortKind')}>
                  <Select
                    style={{ width: '100%' }}
                    value={s.kind || 'auto'}
                    aria-label={tb('excelEditSortKind')}
                    onChange={(v) => updateExcelEditStep(idx, { kind: v })}
                    options={[
                      { value: 'auto', label: tb('excelEditSortKindAuto') },
                      { value: 'number', label: tb('excelEditSortKindNumber') },
                      { value: 'text', label: tb('excelEditSortKindText') },
                    ]}
                  />
                </Field>
              </Col>
            </Row>
            <div style={hintStyle}>{tb('excelEditSortHint')}</div>
          </>
        )
      case 'clean':
        return (
          <>
            <Row gutter={8}>
              <Col span={14}>
                <Field label={tb('excelEditCleanCols')}>
                  <Input
                    aria-label={tb('excelEditCleanCols')}
                    placeholder={tb('excelEditCleanColsPlaceholder')}
                    value={s.cols}
                    onChange={(e) => updateExcelEditStep(idx, { cols: e.target.value })}
                  />
                </Field>
              </Col>
              <Col span={10}>
                <Field label={tb('excelEditCleanCase')}>
                  <Select
                    style={{ width: '100%' }}
                    value={s.case || ''}
                    aria-label={tb('excelEditCleanCase')}
                    onChange={(v) => updateExcelEditStep(idx, { case: v })}
                    options={[
                      { value: '', label: tb('excelEditCaseNone') },
                      { value: 'upper', label: tb('excelEditCaseUpper') },
                      { value: 'lower', label: tb('excelEditCaseLower') },
                      { value: 'title', label: tb('excelEditCaseTitle') },
                    ]}
                  />
                </Field>
              </Col>
            </Row>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 8 }}>
              <Switch size="small" checked={s.trim !== false} onChange={(v) => updateExcelEditStep(idx, { trim: v })} />
              <span className="text-secondary text-sm">{tb('excelEditCleanTrim')}</span>
            </div>
            <Row gutter={8} style={{ marginTop: 8 }}>
              <Col span={12}>
                <Field label={tb('excelEditCleanFind')}>
                  <Input
                    aria-label={tb('excelEditCleanFind')}
                    value={s.find}
                    onChange={(e) => updateExcelEditStep(idx, { find: e.target.value })}
                  />
                </Field>
              </Col>
              <Col span={12}>
                <Field label={tb('excelEditCleanReplace')}>
                  <Input
                    aria-label={tb('excelEditCleanReplace')}
                    value={s.replace}
                    onChange={(e) => updateExcelEditStep(idx, { replace: e.target.value })}
                  />
                </Field>
              </Col>
            </Row>
            <div style={hintStyle}>{tb('excelEditCleanHint')}</div>
          </>
        )
      case 'add_col':
        return (
          <>
            <Field label={tb('excelEditAddValue')}>
              <Input
                aria-label={tb('excelEditAddValue')}
                placeholder={tb('excelEditAddValuePlaceholder')}
                value={s.value}
                onChange={(e) => updateExcelEditStep(idx, { value: e.target.value })}
              />
            </Field>
            <div style={hintStyle}>{tb('excelEditAddValueHint')}</div>
            <Row gutter={8} style={{ marginTop: 8 }}>
              <Col span={14}>
                <Field label={tb('excelEditAddHeader')}>
                  <Input
                    aria-label={tb('excelEditAddHeader')}
                    value={s.header}
                    onChange={(e) => updateExcelEditStep(idx, { header: e.target.value })}
                  />
                </Field>
              </Col>
              <Col span={10}>
                <Field label={tb('excelEditAddAt')}>
                  <Input
                    aria-label={tb('excelEditAddAt')}
                    placeholder={tb('excelEditAddAtPlaceholder')}
                    value={s.at}
                    onChange={(e) => updateExcelEditStep(idx, { at: e.target.value })}
                  />
                </Field>
              </Col>
            </Row>
          </>
        )
      default:
        return null
    }
  }

  return (
    <>
      <Divider style={{ margin: '8px 0 16px' }}>{tb('excelEditStepsTitle')}</Divider>
      <Alert type="info" showIcon style={{ marginBottom: 12 }} description={tb('excelEditStepsHint')} />

      {steps.length === 0 && (
        <div style={{ textAlign: 'center', padding: '16px 0', marginBottom: 10, color: 'var(--text-muted)', border: '1px dashed var(--border-default)', borderRadius: 8 }}>
          {tb('excelEditNoSteps')}
        </div>
      )}

      {steps.map((s, idx) => (
        <div
          key={idx}
          draggable={armedIdx === idx}
          onDragStart={(e) => {
            dragFrom.current = idx
            e.dataTransfer.effectAllowed = 'move'
            e.dataTransfer.setData('text/plain', String(idx))
          }}
          onDragOver={(e) => {
            if (dragFrom.current === null) return
            e.preventDefault()
            e.dataTransfer.dropEffect = 'move'
            if (overIdx !== idx) setOverIdx(idx)
          }}
          onDrop={(e) => {
            e.preventDefault()
            if (dragFrom.current !== null) moveStepTo(dragFrom.current, idx)
            endDrag()
          }}
          onDragEnd={endDrag}
          style={{
            border: `1px solid ${overIdx === idx && dragFrom.current !== idx ? 'var(--accent-primary)' : 'var(--border-default)'}`,
            boxShadow: overIdx === idx && dragFrom.current !== idx ? '0 0 0 1px var(--accent-primary)' : 'none',
            opacity: dragFrom.current === idx ? 0.5 : 1,
            borderRadius: 8, padding: 12, marginBottom: 10, background: 'var(--bg-surface)',
          }}
        >
          <Row gutter={8} align="middle">
            <Col flex="none">
              <span
                aria-hidden="true"
                title={tb('excelEditDragToReorder')}
                onMouseDown={() => setArmedIdx(idx)}
                onMouseUp={() => setArmedIdx(null)}
                style={{ display: 'flex', alignItems: 'center', cursor: 'grab', color: 'var(--text-muted)', padding: '4px 2px' }}
              >
                <GripVertical size={14} />
              </span>
            </Col>
            <Col flex="none"><Tag color="magenta" style={{ margin: 0 }}>{idx + 1}</Tag></Col>
            <Col flex="auto">
              <Select
                style={{ width: '100%' }}
                value={s.op}
                aria-label={tb('excelEditOpLabel')}
                onChange={(v) => changeExcelEditOp(idx, v)}
                options={OP_OPTIONS}
              />
            </Col>
            <Col flex="none">
              <Space size={2}>
                <Button type="text" size="small" icon={<ArrowUp size={14} />} aria-label={tb('excelEditMoveUpAria')} disabled={idx === 0} onClick={() => moveExcelEditStep(idx, -1)} />
                <Button type="text" size="small" icon={<ArrowDown size={14} />} aria-label={tb('excelEditMoveDownAria')} disabled={idx === steps.length - 1} onClick={() => moveExcelEditStep(idx, 1)} />
                <Button danger type="text" size="small" icon={<Trash2 size={14} />} aria-label={tb('excelEditRemoveStepAria')} onClick={() => removeExcelEditStep(idx)} />
              </Space>
            </Col>
          </Row>

          <div style={{ marginTop: 10 }}>{renderBody(s, idx)}</div>
        </div>
      ))}

      <Button type="dashed" block icon={<Plus size={16} />} onClick={() => setSteps(prev => [...prev, newExcelEditStep('delete_rows')])}>
        {tb('excelEditAddStep')}
      </Button>
    </>
  )
}
