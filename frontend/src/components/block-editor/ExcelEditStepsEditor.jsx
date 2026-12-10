import React, { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Plus, Trash2, ArrowUp, ArrowDown, GripVertical } from 'lucide-react'
import { Input, Button, Space, Tag, Divider, Select, Switch, Alert, Row, Col } from 'antd'

/** Danh sách bước có THỨ TỰ của khối "Xử lý Excel" (xóa dòng / lọc theo cột / xóa cột). */
export default function ExcelEditStepsEditor({ steps, setSteps }) {
  const { t } = useTranslation()
  // Đổi loại bước thì tạo object mới sạch — không giữ field của loại cũ (tránh dữ liệu rác lẫn vào)
  const newExcelEditStep = (op) => (
    op === 'filter' ? { op, column: '', mode: 'keep', match: 'contains', text: '', caseSensitive: false }
    : op === 'delete_cols' ? { op, cols: '' }
    : { op: 'delete_rows', rows: '' }
  )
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


  return (
    <>
      <Divider style={{ margin: '8px 0 16px' }}>{t('blockEditor.excelEditStepsTitle')}</Divider>
      <Alert type="info" showIcon style={{ marginBottom: 12 }} description={t('blockEditor.excelEditStepsHint')} />

      {steps.length === 0 && (
        <div style={{ textAlign: 'center', padding: '16px 0', marginBottom: 10, color: 'var(--text-muted)', border: '1px dashed var(--border-default)', borderRadius: 8 }}>
          {t('blockEditor.excelEditNoSteps')}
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
                title={t('blockEditor.excelEditDragToReorder')}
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
                aria-label={t('blockEditor.excelEditOpLabel')}
                onChange={(v) => changeExcelEditOp(idx, v)}
                options={[
                  { value: 'delete_rows', label: t('blockEditor.excelEditOpDeleteRows') },
                  { value: 'filter', label: t('blockEditor.excelEditOpFilter') },
                  { value: 'delete_cols', label: t('blockEditor.excelEditOpDeleteCols') },
                ]}
              />
            </Col>
            <Col flex="none">
              <Space size={2}>
                <Button type="text" size="small" icon={<ArrowUp size={14} />} aria-label={t('blockEditor.excelEditMoveUpAria')} disabled={idx === 0} onClick={() => moveExcelEditStep(idx, -1)} />
                <Button type="text" size="small" icon={<ArrowDown size={14} />} aria-label={t('blockEditor.excelEditMoveDownAria')} disabled={idx === steps.length - 1} onClick={() => moveExcelEditStep(idx, 1)} />
                <Button danger type="text" size="small" icon={<Trash2 size={14} />} aria-label={t('blockEditor.excelEditRemoveStepAria')} onClick={() => removeExcelEditStep(idx)} />
              </Space>
            </Col>
          </Row>

          <div style={{ marginTop: 10 }}>
            {s.op === 'delete_rows' && (
              <>
                <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginBottom: 4 }}>{t('blockEditor.excelEditRowsLabel')}</div>
                <Input
                  aria-label={t('blockEditor.excelEditRowsLabel')}
                  placeholder={t('blockEditor.excelEditRowsPlaceholder')}
                  value={s.rows}
                  onChange={(e) => updateExcelEditStep(idx, { rows: e.target.value })}
                />
              </>
            )}
            {s.op === 'delete_cols' && (
              <>
                <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginBottom: 4 }}>{t('blockEditor.excelEditColsLabel')}</div>
                <Input
                  aria-label={t('blockEditor.excelEditColsLabel')}
                  placeholder={t('blockEditor.excelEditColsPlaceholder')}
                  value={s.cols}
                  onChange={(e) => updateExcelEditStep(idx, { cols: e.target.value })}
                />
              </>
            )}
            {s.op === 'filter' && (
              <>
                <Row gutter={8}>
                  <Col span={9}>
                    <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginBottom: 4 }}>{t('blockEditor.excelEditFilterColumn')}</div>
                    <Input
                      aria-label={t('blockEditor.excelEditFilterColumn')}
                      placeholder={t('blockEditor.excelEditFilterColumnPlaceholder')}
                      value={s.column}
                      onChange={(e) => updateExcelEditStep(idx, { column: e.target.value })}
                    />
                  </Col>
                  <Col span={15}>
                    <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginBottom: 4 }}>{t('blockEditor.excelEditFilterMode')}</div>
                    <Select
                      style={{ width: '100%' }}
                      // Giữ/Xóa × Có chứa/Bằng chính xác gộp trong 1 ô. Bước cũ chưa có
                      // match = 'contains' (backend mặc định như vậy) → hiện đúng lựa chọn cũ.
                      value={`${s.mode || 'keep'}:${s.match || 'contains'}`}
                      aria-label={t('blockEditor.excelEditFilterMode')}
                      onChange={(v) => { const [mode, match] = v.split(':'); updateExcelEditStep(idx, { mode, match }) }}
                      options={[
                        { value: 'keep:contains', label: t('blockEditor.excelEditModeKeep') },
                        { value: 'keep:exact', label: t('blockEditor.excelEditModeKeepExact') },
                        { value: 'remove:contains', label: t('blockEditor.excelEditModeRemove') },
                        { value: 'remove:exact', label: t('blockEditor.excelEditModeRemoveExact') },
                      ]}
                    />
                  </Col>
                </Row>
                <div style={{ fontSize: 12, color: 'var(--text-secondary)', margin: '8px 0 4px' }}>{t('blockEditor.excelEditFilterText')}</div>
                <Input
                  aria-label={t('blockEditor.excelEditFilterText')}
                  placeholder={`${t('blockEditor.excelEditFilterTextPlaceholder')} {{ten_bien}}`}
                  value={s.text}
                  onChange={(e) => updateExcelEditStep(idx, { text: e.target.value })}
                />
                <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginTop: 4 }}>{t('blockEditor.excelEditFilterTextHint')}</div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 8 }}>
                  <Switch size="small" checked={!!s.caseSensitive} onChange={(v) => updateExcelEditStep(idx, { caseSensitive: v })} />
                  <span className="text-secondary text-sm">{t('blockEditor.excelEditCaseSensitive')}</span>
                </div>
              </>
            )}
          </div>
        </div>
      ))}

      <Button type="dashed" block icon={<Plus size={16} />} onClick={() => setSteps(prev => [...prev, newExcelEditStep('delete_rows')])}>
        {t('blockEditor.excelEditAddStep')}
      </Button>
    </>
  )
}
