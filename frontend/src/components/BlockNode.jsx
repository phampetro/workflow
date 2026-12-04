import React, { memo, useEffect, useRef, useContext, createContext } from 'react'
import { Handle, useUpdateNodeInternals } from '@xyflow/react'
import './BlockNode.css'
import { Code2, GitBranch, Flag, Zap, Settings, Trash2, CheckCircle, XCircle, Loader, Timer, Send, Table, Files, Mail, TableProperties, Globe, Radio, Copy, Repeat, AlertTriangle, Terminal, FileSpreadsheet, Hourglass, FormInput, ListFilter, StickyNote, UploadCloud, Scissors } from 'lucide-react'
import { useTranslation } from 'react-i18next'

// Handler Sửa/Xóa/Nhân bản được cấp qua Context (value ổn định, memo hóa ở
// WorkflowEditor) thay vì tiêm closure mới vào data từng node mỗi render.
// Nhờ vậy khi kéo 1 node, data các node khác giữ nguyên reference → memo(BlockNode)
// không re-render toàn canvas mỗi frame. BlockNode gọi kèm `id` của chính nó.
export const NodeActionsContext = createContext(null)
const BLOCK_TYPES = {
  start: {
    label: 'Start',
    icon: <Zap size="0.875rem" />,
    color: '#00d4aa',
    gradient: 'linear-gradient(135deg, #00d4aa, #0891b2)',
    description: 'Điểm bắt đầu workflow',
  },
  error_trigger: {
    label: 'Bắt Lỗi',
    icon: <AlertTriangle size="0.875rem" />,
    color: '#ef4444',
    gradient: 'linear-gradient(135deg, #ef4444, #b91c1c)',
    description: 'Tự động kích hoạt khi có khối lỗi',
  },
  python: {
    label: 'Python Block',
    icon: <Code2 size="0.875rem" />,
    color: '#6c63ff',
    gradient: 'linear-gradient(135deg, #6c63ff, #8b5cf6)',
    description: 'Chạy đoạn code Python',
  },
  condition: {
    label: 'Condition',
    icon: <GitBranch size="0.875rem" />,
    color: '#f59e0b',
    gradient: 'linear-gradient(135deg, #f59e0b, #ef4444)',
    description: 'Rẽ nhánh theo điều kiện',
  },
  loop: {
    label: 'Vòng Lặp',
    icon: <Repeat size="0.875rem" />,
    color: '#ec4899',
    gradient: 'linear-gradient(135deg, #ec4899, #be185d)',
    description: 'Lặp lại theo số lần/điều kiện',
  },
  delay: {
    label: 'Delay',
    icon: <Timer size="0.875rem" />,
    color: '#8b5cf6',
    gradient: 'linear-gradient(135deg, #8b5cf6, #c084fc)',
    description: 'Dừng chờ theo số giây',
  },
  input_vars: {
    label: 'Biến đầu vào',
    icon: <FormInput size="0.875rem" />,
    color: '#f97316',
    gradient: 'linear-gradient(135deg, #f97316, #ea580c)',
    description: 'Chờ người dùng nhập biến giữa chừng',
  },
  queue: {
    label: 'Xếp hàng',
    icon: <Hourglass size="0.875rem" />,
    color: '#64748b',
    gradient: 'linear-gradient(135deg, #64748b, #475569)',
    description: 'Chờ các nhánh khác xong rồi chạy tiếp 1 lần',
  },
  telegram: {
    label: 'Telegram',
    icon: <Send size="0.875rem" />,
    color: '#0088cc',
    gradient: 'linear-gradient(135deg, #0088cc, #33aadd)',
    description: 'Gửi tin nhắn Telegram',
  },
  telegram_listener: {
    label: 'TG Listener',
    icon: <Radio size="0.875rem" />,
    color: '#0088cc',
    gradient: 'linear-gradient(135deg, #00bfff, #0088cc)',
    description: 'Lắng nghe lệnh Telegram',
  },
  email: {
    label: 'Email',
    icon: <Mail size="0.875rem" />,
    color: '#f43f5e',
    gradient: 'linear-gradient(135deg, #f43f5e, #e11d48)',
    description: 'Gửi Email tự động',
  },
  end: {
    label: 'End',
    icon: <Flag size="0.875rem" />,
    color: '#ef4444',
    gradient: 'linear-gradient(135deg, #ef4444, #dc2626)',
    description: 'Kết thúc workflow',
  },
  sql_to_excel: {
    label: 'SQL to Excel',
    icon: <Table size="0.875rem" />,
    color: '#059669',
    gradient: 'linear-gradient(135deg, #059669, #047857)',
    description: 'Xuất kết quả SQL ra Excel',
  },
  excel_to_sql: {
    label: 'Excel to SQL',
    icon: <TableProperties size="0.875rem" />,
    color: '#0284c7',
    gradient: 'linear-gradient(135deg, #0284c7, #0369a1)',
    description: 'Đọc Excel & ghi bảng DB',
  },
  google_sheets_read: {
    label: 'Google Sheets',
    icon: <TableProperties size="0.875rem" />,
    color: '#0f9d58',
    gradient: 'linear-gradient(135deg, #0f9d58, #0b8043)',
    description: 'Đọc dữ liệu từ Google Sheet (Public Link)',
  },
  cloud_upload: {
    label: 'Tải lên đám mây',
    icon: <UploadCloud size="0.875rem" />,
    color: '#0284c7',
    gradient: 'linear-gradient(135deg, #38bdf8, #0284c7)',
    description: 'Tải file lên Google Drive / OneDrive',
  },
  excel_read: {
    label: 'Đọc Excel',
    icon: <FileSpreadsheet size="0.875rem" />,
    color: '#217346',
    gradient: 'linear-gradient(135deg, #217346, #185c37)',
    description: 'Đọc file Excel/CSV thành mảng dữ liệu',
  },
  run_sql_exec: {
    label: 'Chạy Hàm SQL (EXEC)',
    icon: <Terminal size="0.875rem" />,
    color: '#14b8a6',
    gradient: 'linear-gradient(135deg, #14b8a6, #0f766e)',
    description: 'Thực thi hàm/thủ tục SQL và lấy kết quả trả về',
  },
  merge_excel: {
    label: 'Merge Excel',
    icon: <Files size="0.875rem" />,
    color: '#8b5cf6',
    gradient: 'linear-gradient(135deg, #8b5cf6, #6d28d9)',
    description: 'Ghép nhiều file Excel thành 1',
  },
  pivot_excel: {
    label: 'Pivot Excel',
    icon: <TableProperties size="0.875rem" />,
    color: '#f59e0b',
    gradient: 'linear-gradient(135deg, #f59e0b, #d97706)',
    description: 'Tổng hợp dữ liệu (Pivot)',
  },
  excel_edit: {
    label: 'Xử lý Excel',
    icon: <ListFilter size="0.875rem" />,
    color: '#db2777',
    gradient: 'linear-gradient(135deg, #db2777, #9d174d)',
    description: 'Xóa dòng, lọc theo cột, xóa cột trong file Excel',
  },
  split_excel: {
    label: 'Tách Excel',
    icon: <Scissors size="0.875rem" />,
    color: '#0891b2',
    gradient: 'linear-gradient(135deg, #0891b2, #0e7490)',
    description: 'Tách 1 file Excel thành nhiều file',
  },
  browser: {
    label: 'Trình Duyệt',
    icon: <Globe size="0.875rem" />,
    color: '#0ea5e9',
    gradient: 'linear-gradient(135deg, #0ea5e9, #6366f1)',
    description: 'Tự động hóa trình duyệt web',
  },
  // Ghi chú KHÔNG vẽ bằng BlockNode (có component riêng NoteNode, không có cổng nối);
  // khai ở đây để palette, minimap và tBlockType dùng chung bảng với các khối khác.
  note: {
    label: 'Ghi chú',
    icon: <StickyNote size="0.875rem" />,
    color: '#eab308',
    gradient: 'linear-gradient(135deg, #facc15, #eab308)',
    description: 'Ghi chú tự do trên canvas, không chạy',
  },
  delete_files: {
    label: 'Xóa Tập Tin',
    icon: <Trash2 size="0.875rem" />,
    color: '#f43f5e',
    gradient: 'linear-gradient(135deg, #f43f5e, #e11d48)',
    description: 'Xóa tập tin Input/Output',
  },
}

// label/description trong BLOCK_TYPES ở trên là giá trị GỐC (tiếng Việt) — dùng
// làm fallback và làm nội dung mặc định khi tạo instance mới (xem onDrop ở
// WorkflowEditor.jsx). Hiển thị trên UI (palette, node canvas) phải qua hàm này
// để tự đổi theo ngôn ngữ; khoá i18n nằm ở namespace `blockTypes`.
export function tBlockType(t, key, field) {
  const safeKey = BLOCK_TYPES[key] ? key : 'python'
  return t(`blockTypes.${safeKey}.${field}`, BLOCK_TYPES[safeKey][field])
}

const STATUS_STYLES = {
  idle:    { border: 'var(--border-default)', glow: 'none' },
  running: { border: '#22c55e', glow: '0 0 16px rgba(34,197,94,0.4)' },
  success: { border: '#22c55e', glow: '0 0 8px rgba(34,197,94,0.2)' },
  error:   { border: '#ef4444', glow: '0 0 16px rgba(239,68,68,0.4)' },
}

// React Flow neo đường vẽ vào RÌA NGOÀI của hộp handle, không phải tâm
// (getHandlePosition: Position.Right → x + width, Position.Left → x, ...).
//
// CSS gốc của React Flow đặt handle sát biên (left/right/top/bottom: 0) rồi dịch
// ±50% để chấm nằm giữa biên. Đẹp, nhưng khi đó rìa ngoài hộp nằm cách tâm chấm
// nửa chiều rộng → đường vẽ lệch khỏi tâm chấm. Dự án phóng chấm từ 6px (mặc
// định) lên 10px nên độ lệch tăng 3px → 5px, đủ để thấy rõ trên canvas.
//
// Ở đây BỎ dịch chuyển theo trục vuông góc với biên: rìa ngoài hộp trùng đúng
// biên node → điểm neo đường vẽ nằm chính xác trên biên, chấm 10px lùi hẳn vào
// trong node. Vẫn giữ dịch chuyển theo trục còn lại để chấm căn giữa cạnh.
// Giữ nguyên hộp 10px → vùng bấm kéo tạo đường nối không bị teo.
const HANDLE_TRANSLATES = {
  left: 'translate(0, -50%)',
  right: 'translate(0, -50%)',
  top: 'translate(-50%, 0)',
  bottom: 'translate(-50%, 0)',
}

const BlockNode = memo(({ id, data, selected }) => {
  const { t } = useTranslation()
  const actions = useContext(NodeActionsContext)
  const type = BLOCK_TYPES[data.type] || BLOCK_TYPES.python
  const typeLabel = tBlockType(t, data.type, 'label')
  const runStatus = data.runStatus || 'idle'
  const style = STATUS_STYLES[runStatus] || STATUS_STYLES.idle

  const hasSource = data.type !== 'end'
  const hasTarget = data.type !== 'start' && data.type !== 'error_trigger'

  const inPos = data.inPosition || 'left'
  const outPos = data.outPosition || 'right'
  const loopPos = data.loopPosition || 'right'
  const donePos = data.donePosition || 'right'

  // React Flow cache vị trí handle theo lần đo đầu tiên; khi số lượng/vị trí
  // handle đổi (đổi cổng IN/OUT, đổi loại block) phải báo lại để nó đo lại,
  // nếu không cạnh nối vẫn tồn tại trong dữ liệu nhưng vẽ sai/mất trên canvas.
  const updateNodeInternals = useUpdateNodeInternals()
  useEffect(() => {
    updateNodeInternals(id)
  }, [id, inPos, outPos, loopPos, donePos, hasSource, hasTarget, data.type, updateNodeInternals])

  // Thanh nút (Sửa/Sao chép/Xóa) mặc định nổi phía TRÊN node. Nếu node nằm sát mép
  // trên vùng vẽ, thanh này bị .react-flow (overflow:hidden) cắt → không bấm được.
  // Khi rê chuột vào, đo khoảng cách tới đỉnh pane: gần quá thì lật thanh nút xuống DƯỚI.
  // Toggle class imperatively qua ref để KHÔNG tạo state → không re-render node.
  const rootRef = useRef(null)
  const handleMouseEnter = () => {
    const el = rootRef.current
    if (!el) return
    const pane = el.closest('.react-flow')
    if (!pane) return
    const gap = el.getBoundingClientRect().top - pane.getBoundingClientRect().top
    el.classList.toggle('actions-below', gap < 44)
  }

  return (
    <div
      ref={rootRef}
      onMouseEnter={handleMouseEnter}
      className={`block-node ${selected ? 'selected' : ''} status-${runStatus}`}
      style={{
        '--block-color': type.color,
        borderColor: selected ? type.color : style.border,
        boxShadow: selected
          ? `0 0 0 2px ${type.color}44, ${style.glow}`
          : style.glow,
      }}
    >
      {/* Target Handle */}
      {hasTarget && (
        <Handle
          type="target"
          position={inPos}
          className="block-handle block-handle-target"
          style={{ 
            background: type.color, 
            '--handle-translate': HANDLE_TRANSLATES[inPos] || HANDLE_TRANSLATES.left
          }}
          title={t('blockNode.handleIn')}
        />
      )}

      {/* Header */}
      <div className="block-header" style={{ background: type.gradient }}>
        <div className="block-type-icon">{type.icon}</div>
        <span className="block-type-label">{typeLabel}</span>
        <div className="block-status-icon">
          {runStatus === 'running' && <Loader size="0.75rem" className="spinning" />}
          {runStatus === 'success' && <CheckCircle size="0.75rem" color="white" />}
          {runStatus === 'error' && <XCircle size="0.75rem" color="white" />}
        </div>
      </div>

      {/* Body */}
      <div className="block-body">
        {!['browser', 'merge_excel', 'pivot_excel', 'excel_edit', 'split_excel', 'input_vars', 'sql_to_excel', 'delay', 'condition', 'loop'].includes(data.type) && (
          <div className="block-name">{data.label || `${typeLabel} Block`}</div>
        )}
        {data.type === 'delay' ? (
          <div className="block-desc" style={{ color: 'var(--accent-warning)', fontWeight: 600 }}>
            {t('blockNode.delayDesc', { seconds: data.delaySeconds || 3 })}
          </div>
        ) : data.type === 'sql_to_excel' ? (
          <div className="block-desc" style={{ color: 'var(--accent-success)', fontWeight: 600 }}>
            {data.excelFileName || 'export.xlsx'}
          </div>
        ) : data.type === 'merge_excel' ? (
          <div className="block-desc" style={{ color: 'var(--accent-primary)', fontWeight: 600 }}>
            {data.excelFileName || 'merged.xlsx'}
          </div>
        ) : data.type === 'pivot_excel' ? (
          <div className="block-desc" style={{ color: '#f59e0b', fontWeight: 600 }}>
            {data.excelFileName || 'pivot.xlsx'}
          </div>
        ) : data.type === 'excel_edit' ? (
          <div className="block-desc" style={{ color: '#db2777', fontWeight: 600 }}>
            {t('blockNode.excelEditSteps', { count: data.excelEditSteps?.length || 0 })} → {data.excelFileName || 'edited.xlsx'}
          </div>
        ) : data.type === 'split_excel' ? (
          <div className="block-desc" style={{ color: '#0891b2', fontWeight: 600 }}>
            {(data.splitMode || 'files') === 'column'
              ? t('blockNode.splitByColumn', { col: data.splitColumn || '?' })
              : (data.splitMode || 'files') === 'rows'
                ? t('blockNode.splitByRows', { rows: data.splitRowsPerFile || '?' })
                : t('blockNode.splitByFiles', { count: data.splitFileCount || '?' })}
          </div>
        ) : data.type === 'browser' ? (
          <div className="block-desc" style={{ color: '#0ea5e9', fontWeight: 600 }}>
            {data.debugMode ? '🔍 Debug Mode' : '🤖'} {t('blockNode.browserSteps', { count: data.steps?.length || 0 })}
          </div>
        ) : data.type === 'input_vars' ? (
          <div className="block-desc" style={{ color: '#f97316', fontWeight: 600 }}>
            ✍️ {t('blockNode.inputVarsDesc', { count: data.inputFields?.length || 0, timeout: data.inputTimeout || 120 })}
          </div>
        ) : null}



        {data.type === 'condition' && (
          <div className="block-condition">
            <span className="condition-label">if</span>
            <code>
              {(() => {
                const conds = data.conditions || [{
                  condVariable: data.condVariable,
                  condOperator: data.condOperator || '==',
                  condValue: data.condValue
                }];
                if (!conds[0]?.condVariable) return '? == ?';
                if (conds.length === 1) return `${conds[0].condVariable} ${conds[0].condOperator} ${conds[0].condValue}`;
                return `${conds.length} conditions (${data.logicalOperator || 'AND'})`;
              })()}
            </code>
          </div>
        )}

        {data.type === 'loop' && (
          <div className="block-condition" style={{ borderColor: 'rgba(236, 72, 153, 0.2)' }}>
            <span className="condition-label" style={{ color: '#ec4899' }}>loop</span>
            <code style={{ background: 'rgba(236, 72, 153, 0.1)', color: '#ec4899', borderColor: 'rgba(236, 72, 153, 0.2)' }}>
              {(() => {
                const mode = data.loopMode || 'count';
                if (mode === 'count') return t('blockNode.loopCount', { count: data.loopCount || 0 });
                if (mode === 'array') return t('blockNode.loopArray', { name: data.loopArrayVar || 'sheets_data' });
                const conds = data.conditions || [];
                if (!conds[0]?.condVariable) return '? == ?';
                if (conds.length === 1) return `${conds[0].condVariable} ${conds[0].condOperator} ${conds[0].condValue}`;
                return `${conds.length} conditions (${data.logicalOperator || 'AND'})`;
              })()}
            </code>
          </div>
        )}
      </div>

      {/* Actions - always visible */}
      <div className="block-actions">
        <button
          className="block-action-btn"
          onClick={() => actions?.onEdit?.(id)}
          title={t('blockNode.edit')}
          aria-label={t('blockNode.editAria')}
        >
          <Settings size="0.875rem" />
        </button>
        <button
          className="block-action-btn"
          onClick={(e) => { e.stopPropagation(); actions?.onDuplicate?.(id) }}
          title={t('blockNode.duplicateAria')}
          aria-label={t('blockNode.duplicateAria')}
          style={{ color: 'var(--accent-primary)' }}
        >
          <Copy size="0.875rem" />
        </button>
        <button
          className="block-action-btn danger"
          onClick={() => actions?.onDelete?.(id)}
          title={t('blockNode.delete')}
          aria-label={t('blockNode.deleteAria')}
        >
          <Trash2 size="0.875rem" />
        </button>
      </div>

      {/* Source Handles */}
      {(() => {
        const sourceHandles = []
        if (hasSource) {
          if (data.type === 'condition') {
            sourceHandles.push({ id: 'true', pos: loopPos, color: '#22c55e', title: t('blockNode.handleTrue') })
            sourceHandles.push({ id: 'false', pos: donePos, color: '#ef4444', title: t('blockNode.handleFalse') })
          } else if (data.type === 'loop') {
            sourceHandles.push({ id: 'loop', pos: loopPos, color: '#f59e0b', title: t('blockNode.handleLoop') })
            sourceHandles.push({ id: 'true', pos: outPos, color: '#22c55e', title: t('blockNode.handleTrue') })
            sourceHandles.push({ id: 'endloop', pos: donePos, color: '#ef4444', title: t('blockNode.handleEndloop') })
          } else {
            sourceHandles.push({ id: 'default', pos: outPos, color: type.color, title: t('blockNode.handleOut') })
          }

          const posCounts = {}
          sourceHandles.forEach(h => { posCounts[h.pos] = (posCounts[h.pos] || 0) + 1 })

          const posIndexes = {}
          sourceHandles.forEach(h => {
            posIndexes[h.pos] = (posIndexes[h.pos] || 0) + 1
            const total = posCounts[h.pos]
            h.offset = (posIndexes[h.pos] / (total + 1)) * 100
          })
        }

        return sourceHandles.map(h => {
          const isVertical = h.pos === 'top' || h.pos === 'bottom'
          return (
            <Handle
              key={h.id}
              type="source"
              position={h.pos}
              id={h.id}
              className="block-handle block-handle-source"
              style={{
                ...(isVertical ? { left: `${h.offset}%` } : { top: `${h.offset}%` }),
                '--handle-translate': HANDLE_TRANSLATES[h.pos] || HANDLE_TRANSLATES.left,
                background: h.color
              }}
              title={h.title}
            />
          )
        })
      })()}

    </div>
  )
})

BlockNode.displayName = 'BlockNode'

export { BLOCK_TYPES }
export default BlockNode
