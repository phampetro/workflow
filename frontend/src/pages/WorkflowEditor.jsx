import React, { useState, useCallback, useRef, useEffect, useMemo } from 'react'
import { ReactFlow, Background, Controls, MiniMap, addEdge, useNodesState, useEdgesState, BackgroundVariant, MarkerType, ReactFlowProvider, useReactFlow, useNodesInitialized } from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import BlockNode, { BLOCK_TYPES, NodeActionsContext, tBlockType } from '../components/BlockNode'
import NoteNode from '../components/NoteNode'
import DeleteEdge from '../components/DeleteEdge'
import BlockEditorModal from '../components/BlockEditorModal'
import LogViewer, { formatLogTime } from '../components/LogViewer'
import SchedulerPanel from '../components/SchedulerPanel'
import WorkflowHistoryPanel from '../components/WorkflowHistoryPanel'
import InputJsonModal from '../components/InputJsonModal'
import { ArrowLeft, Play, Square, Calendar, Terminal, History, Save, Loader, CheckCircle, AlertCircle, Database, RefreshCw, Trash2 } from 'lucide-react'
import { Button, Drawer, Space, Input, Popconfirm, Tag, Tooltip, App } from 'antd'
import toast from 'react-hot-toast'
import { useTranslation } from 'react-i18next'
import { getWorkflow, updateWorkflow, runWorkflow, stopWorkflow, getWorkflowInput, getRunHistory, deleteRunHistory, getPendingInput } from '../api/client'
import { createLogStream } from '../api/client'
import InputVarsModal from '../components/InputVarsModal'
import useStore from '../store/useStore'
import useUndoRedo from '../hooks/useUndoRedo'
import { canAddBlock, isFeatureDisabled } from '../config/blockRules'

const nodeTypes = { block: BlockNode, note: NoteNode }
const edgeTypes = { custom: DeleteEdge }

const getBlockGroups = (t) => [
  { title: t('workflowEditor.groupStartEnd'), items: ['start', 'end'] },
  { title: t('workflowEditor.groupBranching'), items: ['condition', 'loop', 'delay', 'queue', 'input_vars'] },
  { title: t('workflowEditor.groupPythonCode'), items: ['python'] },
  { title: t('workflowEditor.groupWebAutomation'), items: ['browser'] },
  { title: t('workflowEditor.groupDataProcessing'), items: ['google_sheets_read', 'excel_read', 'excel_edit', 'merge_excel', 'split_excel', 'pivot_excel'] },
  { title: t('workflowEditor.groupDatabase'), items: ['sql_to_excel', 'excel_to_sql', 'run_sql_exec'] },
  { title: t('workflowEditor.groupMessaging'), items: ['telegram', 'telegram_listener', 'email', 'cloud_upload'] },
  { title: t('workflowEditor.groupSystem'), items: ['error_trigger', 'delete_files'] },
  { title: t('workflowEditor.groupUtility'), items: ['note'] }
];

// Nhãn mặc định của Start/End khi TẠO WORKFLOW MỚI theo ngôn ngữ đang chọn lúc đó.
// Workflow đã lưu trước đây giữ nguyên tên cũ — đây chỉ là giá trị khởi tạo, không
// migrate ngược, cùng tinh thần "log theo ngôn ngữ tại thời điểm chạy" ở backend.
const getDefaultGraph = (t) => ({
  nodes: [
    { id: 'start-1', type: 'block', position: { x: 50, y: 150 },  data: { type: 'start', label: t('workflowEditor.defaultStartLabel'), description: t('workflowEditor.defaultStartDescription') } },
    { id: 'end-1',   type: 'block', position: { x: 500, y: 150 }, data: { type: 'end',   label: t('workflowEditor.defaultEndLabel'), description: t('workflowEditor.defaultEndDescription') } },
  ],
  edges: [],
})

const EDGE_STYLE = { stroke: '#0d9488', strokeWidth: 2 }

let nodeIdCounter = 100

function WorkflowEditorInner({ workflow, project, onBack }) {
  const { message, modal } = App.useApp()
  const { t } = useTranslation()
  const BLOCK_GROUPS = useMemo(() => getBlockGroups(t), [t])
  const [nodes, setNodes, onNodesChange] = useNodesState([])
  const [edges, setEdges, onEdgesChange] = useEdgesState([])
  const [editingNode, setEditingNode] = useState(null)
  const [showLogs, setShowLogs] = useState(false)
  const [showScheduler, setShowScheduler] = useState(false)
  const [showHistory, setShowHistory] = useState(false)
  const [searchBlock, setSearchBlock] = useState('')
  const [showInputModal, setShowInputModal] = useState(false)
  const [inputData, setInputData] = useState({})
  const [inputKeys, setInputKeys] = useState([])
  const [saveStatus, setSaveStatus] = useState('saved')
  const historyPanelRef = useRef(null)

  const { takeSnapshot, undo, redo } = useUndoRedo()

  const currentRunId = useStore((s) => s.activeRuns[workflow?.id] || null)
  const isRunning = !!currentRunId
  const [viewingRunId, setViewingRunId] = useState(null)

  useEffect(() => {
    if (currentRunId) {
      setViewingRunId(currentRunId)
    }
  }, [currentRunId])

  const [wfData, setWfData] = useState(workflow)
  const [pendingInput, setPendingInput] = useState(null)
  const [checkingStatus, setCheckingStatus] = useState(true)
  const saveTimer = useRef(null)
  const reactFlowWrapper = useRef(null)
  const { screenToFlowPosition, fitView } = useReactFlow()
  // true khi TẤT CẢ node đã được React Flow đo kích thước xong (không phải chỉ set vào state).
  // Dùng để fitView đúng khoảnh khắc canvas sẵn sàng, thay cho setTimeout đoán mò.
  const nodesInitialized = useNodesInitialized()

  // Refs giữ state mới nhất để các callback (đặc biệt là closure gắn vào edge)
  // không bao giờ đọc phải state cũ (stale closure)
  const nodesRef = useRef(nodes)
  const edgesRef = useRef(edges)
  useEffect(() => { nodesRef.current = nodes }, [nodes])
  useEffect(() => { edgesRef.current = edges }, [edges])
  // Chỉ cho phép auto-save/snapshot sau khi graph đã tải xong từ server
  const graphLoadedRef = useRef(false)
  // Chặn fitView tự động chạy lại sau lần fit đầu tiên của mỗi workflow — reset khi
  // đổi workflow (trong effect load bên dưới). Nhờ vậy thêm/kéo khối KHÔNG bị fit lại giật màn hình.
  const didInitialFitRef = useRef(false)
  // ETag: server updated_at của lần load/save gần nhất - gửi kèm để BE phát hiện
  // "người khác đã lưu trong lúc bạn đang sửa" và trả 409.
  const expectedUpdatedAtRef = useRef(null)
  // JSON graph của lần lưu/tải gần nhất — autosave so với nó để bỏ lệnh ghi thừa
  const lastSavedGraphRef = useRef(null)
  const conflictDialogOpenRef = useRef(false)

  const proj  = project  || { name: 'Project', color: '#0d9488' }

  useEffect(() => {
    if (!workflow?.id) return
    // Đổi workflow → cho phép fitView tự động chạy lại 1 lần cho graph mới
    didInitialFitRef.current = false
    getWorkflow(workflow.id).then((res) => {
      const wf = res.data
      setWfData(wf)
      expectedUpdatedAtRef.current = wf.updated_at || null
      if (wf.graph_json) {
        try {
          const graph = JSON.parse(wf.graph_json)
          const loadedNodes = (graph.nodes || []).map(n => ({
            ...n,
            // runStatus là trạng thái TẠM của một lượt chạy, không bao giờ được lấy từ DB.
            // Bản cũ lưu nhầm runStatus vào graph_json → mở workflow lên là 3 khối nháy
            // xanh + xoay vòng vĩnh viễn dù đã dừng. Ép về 'idle' để tự chữa dữ liệu cũ.
            data: { ...n.data, runStatus: 'idle', onEdit: undefined, onDelete: undefined },
          }))
          // Remove duplicate nodes by ID (keep first occurrence)
          const seenIds = new Set()
          const uniqueNodes = loadedNodes.filter(n => {
            if (seenIds.has(n.id)) return false
            seenIds.add(n.id)
            return true
          })
          const loadedEdges = (graph.edges || []).map(e => {
            const cleanEdge = { ...e, type: 'custom' }
            cleanEdge.markerEnd = { type: MarkerType.ArrowClosed, color: '#0d9488' }
            return cleanEdge
          })
          // Remove duplicate edges
          const seenEdgeIds = new Set()
          const uniqueEdges = loadedEdges.filter(e => {
            const edgeId = `${e.source}-${e.target}-${e.sourceHandle || 'default'}-${e.targetHandle || 'default'}`
            if (seenEdgeIds.has(edgeId)) return false
            seenEdgeIds.add(edgeId)
            return true
          })
          // Sync nodeIdCounter lên cao hơn ID lớn nhất đang có để tránh tạo ID trùng
          uniqueNodes.forEach(n => {
            const parts = n.id.split('-')
            const num = parseInt(parts[parts.length - 1], 10)
            if (!isNaN(num) && num >= nodeIdCounter) nodeIdCounter = num + 1
          })
          setNodes(uniqueNodes)
          setEdges(uniqueEdges)
          lastSavedGraphRef.current = serializeGraph(uniqueNodes, uniqueEdges)
          graphLoadedRef.current = true
          // fitView do effect [nodesInitialized] bên dưới lo — chạy đúng khi node đo xong
        } catch { setNodesFromDefault() }
      } else {
        setNodesFromDefault()
      }
    }).catch(e => {
      toast.error(t('workflowEditor.loadError', { message: e.message }))
    })

    getWorkflowInput(workflow.id).then((res) => {
      setInputData(res.data)
      setInputKeys(Object.keys(res.data || {}).filter(k => k !== '__raw_text__'))
    }).catch(() => {})

    // Khôi phục trạng thái đang chạy hoặc xem log cũ (khi user vào màn hình)
    getRunHistory(workflow.id, 5).then(res => {
      const runs = res.data || []
      const runningRun = runs.find(r => r.status === 'running')
      const latestRun = runs[0]

      if (runningRun) {
        setViewingRunId(runningRun.id)
        useStore.getState().setActiveRun(workflow.id, runningRun.id)
        setShowLogs(true)
      } else if (latestRun) {
        setViewingRunId(latestRun.id)
        useStore.getState().clearActiveRun(workflow.id)
      }
    }).catch(() => {}).finally(() => setCheckingStatus(false))
    // eslint-disable-next-line react-hooks/exhaustive-deps -- tải graph khi đổi workflow; setter của React Flow ổn định, t chỉ dùng cho graph mặc định
  }, [workflow?.id])

  // Auto-fit khi vào workflow: chạy đúng khoảnh khắc React Flow đã đo xong TẤT CẢ node
  // (nodesInitialized), nên luôn ôm trọn sơ đồ dù graph lớn/máy chậm. didInitialFitRef
  // đảm bảo chỉ fit 1 lần cho mỗi lần load — kéo/thêm khối về sau không bị fit lại.
  useEffect(() => {
    if (nodesInitialized && graphLoadedRef.current && !didInitialFitRef.current) {
      didInitialFitRef.current = true
      fitView({ padding: 0.2, duration: 300 })
    }
  }, [nodesInitialized, fitView])

  // Lắng nghe SSE log để cập nhật trạng thái Node (Real-time Status) và Store
  useEffect(() => {
    if (!currentRunId) return

    // Reset toàn bộ trạng thái runStatus về 'idle' khi bắt đầu run
    setNodes(nds => nds.map(n => ({
      ...n,
      data: { ...n.data, runStatus: 'idle' }
    })))

    const cached = useStore.getState().runLogs[currentRunId] || []
    
    const cleanup = createLogStream(
      currentRunId,
      (batch) => {
        // 1. Lưu log vào store — cả lô 1 lần (xem createLogStream)
        useStore.getState().appendLogs(currentRunId, batch.map(data => ({
          time: formatLogTime(data.time),
          level: data.level || 'info',
          msg: data.message || ''
        })))

        // 2+3. Trạng thái khối: duyệt cả lô THEO ĐÚNG THỨ TỰ trên một bảng tạm rồi
        // chỉ setNodes 1 lần. Gọi setNodes theo từng dòng làm React Flow vẽ lại canvas
        // hàng nghìn lần khi backend đổ lịch sử → treo tab.
        setNodes(nds => {
          const status = new Map(nds.map(n => [n.id, n.data.runStatus]))
          for (const data of batch) {
            if (data.block_id && status.has(data.block_id)) {
              // Backend gửi level CHỮ THƯỜNG ('error'/'success'/'info'/'warning'). Trước đây so
              // sánh với 'ERROR'/'SUCCESS' nên không bao giờ khớp → mọi khối kẹt ở 'running'
              // và nháy xanh mãi. Chuẩn hoá về chữ thường trước khi so.
              const level = String(data.level || '').toLowerCase()
              const cur = status.get(data.block_id)
              let nextStatus = cur
              if (level === 'error') nextStatus = 'error'
              else if (level === 'success') nextStatus = 'success'
              else if (cur !== 'error' && cur !== 'success') nextStatus = 'running'
              status.set(data.block_id, nextStatus)
            }

            // Kết thúc run — dựa vào field `event` (ổn định, không đổi theo
            // ngôn ngữ log), KHÔNG so khớp chuỗi `message` nữa: từ khi log song ngữ,
            // message có thể là tiếng Anh tuỳ ngôn ngữ lúc chạy.
            const doneOk = data.event === 'workflow_done'
            const doneErr = data.event === 'workflow_system_error' || data.event === 'workflow_failed'
            const doneStop = data.event === 'workflow_stopped'
            if (doneOk || doneErr || doneStop) {
              // Khối nào còn 'running' thì phải thôi nháy: hoàn thành → success,
              // còn dừng/lỗi hệ thống → idle (không báo success sai sự thật).
              const fallback = doneOk ? 'success' : 'idle'
              for (const [id, s] of status) if (s === 'running') status.set(id, fallback)
            }
          }
          let changed = false
          const next = nds.map(n => {
            const s = status.get(n.id)
            if (s === n.data.runStatus) return n
            changed = true
            return { ...n, data: { ...n.data, runStatus: s } }
          })
          return changed ? next : nds
        })
        // Quét `event` ngoài updater của setNodes: updater có thể chạy trễ / chạy 2 lần
        // (StrictMode), không dựa vào cờ đặt bên trong nó cho side effect.
        const runEnded = batch.some(d => (
          d.event === 'workflow_done' || d.event === 'workflow_system_error'
          || d.event === 'workflow_failed' || d.event === 'workflow_stopped'
        ))
        if (runEnded) useStore.getState().clearActiveRun(wfData?.id)
      },
      (err) => { console.error('SSE Error:', err) },
      cached.length
    )

    return () => cleanup()
  }, [currentRunId, setNodes, wfData?.id])

  const handleDeleteHistory = async () => {
    try {
      await deleteRunHistory(wfData?.id)
      message.success(t('workflowEditor.historyDeleted'))
      historyPanelRef.current?.loadHistory()
    } catch (err) {
      toast.error(t('workflowEditor.historyDeleteError', { message: err.message }))
    }
  }

  const setNodesFromDefault = () => {
    const defaultGraph = getDefaultGraph(t)
    setNodes(defaultGraph.nodes)
    setEdges(defaultGraph.edges)
    graphLoadedRef.current = true
    // fitView do effect [nodesInitialized] bên dưới lo
  }

  const triggerAutoSave = useCallback(() => {
    // Chỉ lưu sau khi graph đã tải từ server — chống HMR/remount làm state rỗng đè lên database.
    // Dữ liệu lưu được đọc từ ref TẠI THỜI ĐIỂM timer chạy nên luôn là state mới nhất.
    if (!graphLoadedRef.current) return

    setSaveStatus('unsaved')
    if (saveTimer.current) clearTimeout(saveTimer.current)
    saveTimer.current = setTimeout(() => {
      saveGraph(nodesRef.current, edgesRef.current)
    }, 1500)
    // saveGraph khai báo PHÍA DƯỚI: đưa vào mảng phụ thuộc là truy cập biến trước khi
    // khởi tạo (TDZ) → sập khi render. Đổi ngôn ngữ giữa chừng chỉ làm hộp thoại xung đột
    // 409 dùng ngôn ngữ cũ tới lần mở workflow sau — chấp nhận được.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [wfData?.id])

  // Huỷ autosave đang chờ khi rời màn hình. App.jsx render WorkflowEditor có điều
  // kiện nên bấm "Quay lại" là unmount thật: nếu không dọn, timer vẫn nổ sau đó và
  // dialog "Xung đột khi lưu" có thể bật lên giữa màn hình Dashboard — người dùng
  // không hiểu vì đang không ở trong editor, mà bấm nhầm là reload mất state.
  useEffect(() => () => {
    if (saveTimer.current) {
      clearTimeout(saveTimer.current)
      saveTimer.current = null
    }
  }, [])

  const handleUndo = useCallback(() => {
    const previous = undo(nodesRef.current, edgesRef.current);
    if (previous) {
      setNodes(previous.nodes);
      setEdges(previous.edges);
      setTimeout(() => triggerAutoSave(), 0);
    }
  }, [undo, setNodes, setEdges, triggerAutoSave]);

  const handleRedo = useCallback(() => {
    const next = redo(nodesRef.current, edgesRef.current);
    if (next) {
      setNodes(next.nodes);
      setEdges(next.edges);
      setTimeout(() => triggerAutoSave(), 0);
    }
  }, [redo, setNodes, setEdges, triggerAutoSave]);

  useEffect(() => {
    const handleKeyDown = (e) => {
      // Không undo nếu đang gõ chữ trong form
      const ae = document.activeElement;
      if (ae && (ae.tagName === 'INPUT' || ae.tagName === 'TEXTAREA' || ae.isContentEditable)) {
        return;
      }
      
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z') {
        if (e.shiftKey) {
          e.preventDefault();
          handleRedo();
        } else {
          e.preventDefault();
          handleUndo();
        }
      } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'y') {
        e.preventDefault();
        handleRedo();
      }
    };
    
    document.addEventListener('keydown', handleKeyDown);
    return () => document.removeEventListener('keydown', handleKeyDown);
  }, [handleUndo, handleRedo]);

  const saveGraph = useCallback(async (currentNodes, currentEdges, { force = false } = {}) => {
    if (!wfData?.id) return
    setSaveStatus('saving')
    const graphJson = serializeGraph(currentNodes, currentEdges)
    // Không đổi gì so với lần lưu/tải gần nhất → không gửi. Trước đây vừa mở workflow
    // là có 1 lệnh PUT (React Flow đo kích thước node → kích hoạt autosave): ghi thừa,
    // đổi updated_at, dễ gây 409 giữa 2 tab.
    if (!force && graphJson === lastSavedGraphRef.current) {
      setSaveStatus('saved')
      return { ok: true }
    }
    const payload = { graph_json: graphJson }
    if (!force && expectedUpdatedAtRef.current) {
      payload.expected_updated_at = expectedUpdatedAtRef.current
    }
    try {
      const res = await updateWorkflow(wfData.id, payload)
      expectedUpdatedAtRef.current = res.data?.updated_at || expectedUpdatedAtRef.current
      lastSavedGraphRef.current = graphJson
      setSaveStatus('saved')
      return { ok: true }
    } catch (err) {
      // BE trả 409 khi FE gửi expected_updated_at khác giá trị hiện tại - có người khác đã lưu
      const detail = err?.response?.data?.detail || err?.response?.data
      const isConflict = err?.response?.status === 409 || detail?.error === 'conflict'
      if (isConflict && !force) {
        setSaveStatus('error')
        if (conflictDialogOpenRef.current) return { ok: false }
        conflictDialogOpenRef.current = true
        modal.confirm({
          title: t('workflowEditor.conflictTitle'),
          content: t('workflowEditor.conflictContent'),
          // Ghi đè là hành động PHÁ HUỶ nên phải là lựa chọn chủ động (nút chính,
          // tô đỏ). Trước đây nó nằm ở onCancel — mà Modal.confirm mặc định
          // keyboard:true + maskClosable nên bấm Esc hoặc lỡ click ra ngoài là
          // ghi đè cưỡng bức, xoá mất công việc của tab kia mà không hỏi lại.
          okText: t('workflowEditor.conflictOverwrite'),
          okButtonProps: { danger: true },
          cancelText: t('workflowEditor.conflictReload'),
          closable: false,
          keyboard: false,
          maskClosable: false,
          onOk: () => {
            conflictDialogOpenRef.current = false
            expectedUpdatedAtRef.current = detail?.server_updated_at || null
            saveGraph(currentNodes, currentEdges, { force: true })
          },
          onCancel: () => {
            conflictDialogOpenRef.current = false
            window.location.reload()
          },
        })
      } else {
        setSaveStatus('error')
      }
      return { ok: false }
    }
  }, [wfData?.id, modal, t])

  const handleNodesChange = useCallback((changes) => {
    // Xóa bằng phím Delete/Backspace cũng phải vào lịch sử undo
    if (changes.some(c => c.type === 'remove')) {
      takeSnapshot(nodesRef.current, edgesRef.current)
    }
    onNodesChange(changes)
    // Chỉ lưu khi có thay đổi thực sự (bỏ qua select để không ghi đè vô nghĩa)
    if (changes.some(c => c.type !== 'select')) {
      triggerAutoSave()
    }
  }, [onNodesChange, triggerAutoSave, takeSnapshot])

  const handleEdgesChange = useCallback((changes) => {
    if (changes.some(c => c.type === 'remove')) {
      takeSnapshot(nodesRef.current, edgesRef.current)
    }
    onEdgesChange(changes)
    if (changes.some(c => c.type !== 'select')) {
      triggerAutoSave()
    }
  }, [onEdgesChange, triggerAutoSave, takeSnapshot])

  const handleManualSave = () => {
    if (saveTimer.current) clearTimeout(saveTimer.current)
    saveGraph(nodes, edges)
  }

  const handleDeleteEdge = useCallback((edgeId) => {
    // Đọc từ ref để không bao giờ snapshot/lưu state cũ, dù closure này được gắn từ lâu
    takeSnapshot(nodesRef.current, edgesRef.current)
    setEdges(eds => eds.filter(e => e.id !== edgeId))
    triggerAutoSave()
  }, [triggerAutoSave, takeSnapshot, setEdges])

  // Thêm/kéo/xóa điểm uốn (waypoint) của 1 cạnh — lưu vào edge.data.waypoints (autosave lo phần lưu)
  const handleEdgeWaypoints = useCallback((edgeId, waypoints) => {
    takeSnapshot(nodesRef.current, edgesRef.current)
    setEdges(eds => eds.map(e => e.id === edgeId ? { ...e, data: { ...e.data, waypoints } } : e))
    triggerAutoSave()
  }, [triggerAutoSave, takeSnapshot, setEdges])

  const onConnect = useCallback(
    (params) => {
      takeSnapshot(nodesRef.current, edgesRef.current)
      setEdges(eds => addEdge({
        ...params, animated: true,
        type: 'custom',
        style: EDGE_STYLE,
        markerEnd: { type: MarkerType.ArrowClosed, color: '#0d9488' },
      }, eds))
      triggerAutoSave()
    },
    [triggerAutoSave, takeSnapshot, setEdges]
  )

  // useCallback để 3 handler này giữ reference ổn định giữa các render —
  // nhờ vậy nodeActions (Context value, useMemo bên dưới) không đổi reference,
  // memo(BlockNode) không bị vô hiệu → không re-render toàn bộ node khi gõ search/autosave/kéo node.
  // Đọc node từ nodesRef.current để không cần `nodes` làm dependency.
  const openEditor = useCallback((nodeId) => {
    const node = nodesRef.current.find((n) => n.id === nodeId)
    // Ghi chú gõ thẳng trên tờ giấy, không có drawer cấu hình
    if (node && node.type !== 'note') setEditingNode(node)
  }, [])

  // Sửa nội dung/màu/cỡ chữ ghi chú. snapshot=false cho các lần commit sau của cùng một
  // phiên gõ (NoteNode lo) để cả phiên gõ chỉ là 1 mục Ctrl+Z.
  const changeNote = useCallback((nodeId, patch, { snapshot = true } = {}) => {
    if (snapshot) takeSnapshot(nodesRef.current, edgesRef.current)
    setNodes(nds => nds.map(n => n.id === nodeId ? { ...n, data: { ...n.data, ...patch } } : n))
    triggerAutoSave()
  }, [takeSnapshot, setNodes, triggerAutoSave])

  const snapshotNow = useCallback(() => takeSnapshot(nodesRef.current, edgesRef.current), [takeSnapshot])

  const deleteNode = useCallback((nodeId) => {
    takeSnapshot(nodesRef.current, edgesRef.current)
    setNodes(nds => nds.filter((n) => n.id !== nodeId))
    setEdges(eds => eds.filter((e) => e.source !== nodeId && e.target !== nodeId))
    triggerAutoSave()
  }, [takeSnapshot, setNodes, setEdges, triggerAutoSave])

  const duplicateNode = useCallback((nodeId) => {
    takeSnapshot(nodesRef.current, edgesRef.current)
    setNodes(prev => {
      const original = prev.find((n) => n.id === nodeId)
      if (!original) return prev
      const newId = `${original.data.type}-${++nodeIdCounter}`
      const newNode = {
        ...original,
        id: newId,
        position: { x: original.position.x + 40, y: original.position.y + 80 },
        selected: false,
        data: { ...original.data, onEdit: undefined, onDelete: undefined, onDuplicate: undefined },
      }
      return [...prev, newNode]
    })
    triggerAutoSave()
  }, [takeSnapshot, setNodes, triggerAutoSave])

  const handleSaveBlock = (nodeId, data) => {
    takeSnapshot(nodes, edges)
    const newNodes = nodes.map((n) =>
      n.id === nodeId ? { ...n, data: { ...n.data, ...data } } : n
    )
    setNodes(newNodes)
    setEditingNode(null)
    if (saveTimer.current) clearTimeout(saveTimer.current)
    saveGraph(newNodes, edges)
  }

  const handleUpdateNode = async (nodeId, data) => {
    takeSnapshot(nodes, edges)
    const newNodes = nodes.map((n) =>
      n.id === nodeId ? { ...n, data: { ...n.data, ...data } } : n
    )
    setNodes(newNodes)
    if (saveTimer.current) clearTimeout(saveTimer.current)
    return saveGraph(newNodes, edges)
  }

  const handleRun = async () => {
    if (!wfData?.id) return
    if (saveTimer.current) clearTimeout(saveTimer.current)
    // Lưu THẤT BẠI (thường là 409 xung đột) thì KHÔNG được chạy: backend sẽ chạy
    // graph của tab kia trong khi màn hình đang hiển thị graph của tab này — log
    // tô sáng sai khối, kết quả sai, rất khó lần ra nguyên nhân.
    const saved = await saveGraph(nodes, edges)
    if (saved && !saved.ok) {
      toast.error(t('workflowEditor.runBlockedUnsaved'))
      return
    }

    setShowLogs(true)
    try {
      const res = await runWorkflow(wfData.id)
      const run_id = res.data.run_id
      useStore.getState().clearLogs(run_id)
      useStore.getState().setActiveRun(wfData.id, run_id)
      toast.success(t('workflowEditor.runActivated'))
    } catch (e) {
      toast.error(t('workflowEditor.runError', { message: e.message }))
      useStore.getState().clearActiveRun(wfData.id)
    }
  }

  const handleStop = async () => {
    if (wfData?.id) {
      // Không clear activeRun ngay - đợi khối cuối chạy nốt và log "⏹ Đã dừng" bay về
      // (handleRunFinished sẽ clear). Trước đây clear luôn khiến nút chuyển "Chạy" trong
      // khi block cuối còn xử lý vài trăm ms.
      await stopWorkflow(wfData.id).catch(() => {})
    }
  }

  // Nút Dừng/Chạy phải theo TRẠNG THÁI THẬT của run (đọc từ DB), không chỉ dựa vào
  // LogViewer bắt được dòng log kết thúc — cơ chế đó dễ lỡ: lỗi qua nhánh return sớm
  // không phát log cuối, log đã nằm trong cache trước khi SSE nối, hoặc user đóng panel log.
  // Backend luôn gọi _finish_run (success/error/stopped) nên status DB luôn cập nhật.
  useEffect(() => {
    if (!isRunning || !wfData?.id || !currentRunId) return
    let cancelled = false
    const check = async () => {
      try {
        const res = await getRunHistory(wfData.id, 5)
        const runs = res.data || []
        const run = runs.find(r => r.id === currentRunId)

        // Workflow có khối "Lệnh Telegram" chạy NHIỀU run song song: 1 run thường trú
        // giữ Listener (chạy tới khi bấm Dừng) + mỗi lệnh (runall/runscript...) sinh
        // thêm 1 run riêng. Nếu cứ bám run giữ Listener thì màn hình không hiện log
        // của run vừa được lệnh Telegram kích hoạt. Backend trả runs theo started_at
        // giảm dần → run nằm TRƯỚC run hiện tại trong mảng là run mới hơn.
        //
        // Dò theo VỊ TRÍ trong danh sách, KHÔNG theo status==='running' của run mới.
        // Bản cũ chỉ bắt được nếu run mới đó CÒN đang chạy đúng lúc tick 1.5s này tới
        // — 8% run trong lịch sử thực tế xong dưới 1.5s (1 câu SQL + 1 tin trả lời là
        // xong), nên phần lớn lượt Telegram chạy nhanh không bao giờ được phát hiện:
        // nó bắt đầu VÀ kết thúc lọt giữa hai lần poll, màn hình vẫn đứng ở log rỗng
        // của run giữ Listener dù dữ liệu thật đã nằm sẵn trong DB.
        const curIdx = runs.findIndex(r => r.id === currentRunId)
        const newerRun =
          curIdx > 0 ? runs[0]                                        // có run đứng trước -> chắc chắn mới hơn
          : curIdx === -1 && runs[0]?.id !== currentRunId ? runs[0]    // run đang xem rớt khỏi top-5 (bot bận,
          : null                                                      // dồn dập ≥5 lượt mới) -> vẫn còn việc mới
        if (!cancelled && newerRun) {
          useStore.getState().setActiveRun(wfData.id, newerRun.id)
          return
        }

        if (!cancelled && run && run.status !== 'running') {
          useStore.getState().clearActiveRun(wfData.id)
          // Dự phòng cho khi lỡ mất dòng log kết thúc (SSE reconnect, đóng panel log...):
          // vẫn phải tắt hiệu ứng đang chạy trên khối, không để nháy vô tận.
          const fallback = run.status === 'success' ? 'success' : 'idle'
          setNodes(nds => nds.map(n => (
            n.data.runStatus === 'running'
              ? { ...n, data: { ...n.data, runStatus: fallback } }
              : n
          )))
        }
      } catch { /* mạng lỗi tạm — lần poll sau thử lại */ }
    }
    check() // kiểm tra ngay để bắt run kết thúc rất nhanh
    const interval = setInterval(check, 1500)
    return () => { cancelled = true; clearInterval(interval) }
  }, [isRunning, wfData?.id, currentRunId, setNodes])

  // Poll yêu cầu nhập biến (khối input_vars) khi đang chạy → hiện modal nhập
  useEffect(() => {
    if (!isRunning || !currentRunId) { setPendingInput(null); return }
    let cancelled = false
    const check = async () => {
      try {
        const res = await getPendingInput(currentRunId)
        const p = res.data
        if (!cancelled) setPendingInput(p && p.fields ? { ...p, runId: currentRunId } : null)
      } catch { /* mạng lỗi tạm — lần sau thử lại */ }
    }
    check()
    const interval = setInterval(check, 1500)
    return () => { cancelled = true; clearInterval(interval) }
  }, [isRunning, currentRunId])

  // Drag and drop support
  const onDragStart = (event, nodeType) => {
    event.dataTransfer.setData('application/reactflow', nodeType)
    event.dataTransfer.effectAllowed = 'move'
  }

  const onDragOver = useCallback((event) => {
    event.preventDefault()
    event.dataTransfer.dropEffect = 'move'
  }, [])

  const onDrop = useCallback(
    (event) => {
      event.preventDefault()
      const type = event.dataTransfer.getData('application/reactflow')
      // Guard: bỏ qua nếu không phải block type hợp lệ từ palette (tránh nhầm với drag node nội bộ)
      if (!type || !BLOCK_TYPES[type]) return

      // Luật tương thích khối: chặn thêm khối xung khắc với khối đang có
      const allow = canAddBlock(nodesRef.current, type)
      if (!allow.ok) {
        toast.error(allow.msg)
        return
      }

      const position = screenToFlowPosition({
        x: event.clientX,
        y: event.clientY,
      })

      // Ghi chú: node loại 'note' (không cổng nối), có kích thước tường minh để kéo giãn,
      // được chọn sẵn → NoteNode tự đặt con trỏ vào để gõ ngay.
      if (type === 'note') {
        setNodes(nds => [
          ...nds.map(n => n.selected ? { ...n, selected: false } : n),
          {
            id: `note-${++nodeIdCounter}`, type: 'note', position, width: 240, height: 160, selected: true,
            data: { type: 'note', label: tBlockType(t, 'note', 'label'), text: '', noteColor: 'yellow', noteSize: 'md' },
          },
        ])
        triggerAutoSave()
        return
      }

      const id = `${type}-${++nodeIdCounter}`
      const newNode = {
        id,
        type: 'block',
        position,
        data: {
          type,
          label: tBlockType(t, type, 'label'),
          description: tBlockType(t, type, 'description'),
          code: type === 'python' ? '# Viết code Python của bạn\noutput_data = input_data\nprint("Done!")' : undefined,
          condition: type === 'condition' ? 'input_data is not None' : undefined,
          delaySeconds: type === 'delay' ? 3 : undefined,
          telegramMessage: type === 'telegram' ? 'Xin chào, đây là tin nhắn từ Workflow!\nDữ liệu: {input_data}' : undefined,
          telegramParseMode: type === 'telegram' ? 'HTML' : undefined,
          telegramAttachments: type === 'telegram' ? [] : undefined,
          telegramAction: type === 'telegram' ? 'send' : undefined,
          telegramListenerCommands: type === 'telegram_listener' ? [
            { command: '/hi', reply: 'Xin chào! 👋', runWorkflow: false }
          ] : undefined,
          steps: type === 'browser' ? [] : undefined,
          debugMode: type === 'browser' ? false : undefined,
          inputFields: type === 'input_vars' ? [{ name: 'bien_1', label: 'Nhập giá trị', type: 'text', required: true, defaultValue: '' }] : undefined,
          inputTimeout: type === 'input_vars' ? 120 : undefined,
          sqlCommand: type === 'run_sql_exec' ? '' : undefined,
          sqlExecDbConfigKey: type === 'run_sql_exec' ? '' : undefined,
          sqlExecTimeout: type === 'run_sql_exec' ? 7200 : undefined,
        },
      }

      setNodes(nds => [...nds, newNode])
      triggerAutoSave()
    },
    [screenToFlowPosition, triggerAutoSave, t, setNodes]
  )

  // Cấp 3 handler qua Context với value ổn định (chỉ đổi khi handler đổi — mà chúng
  // đã useCallback nên gần như không bao giờ). Trước đây tiêm closure vào data từng
  // node khiến mọi node re-render mỗi frame kéo; nay node nhận `nodes` nguyên bản,
  // node không đổi giữ nguyên reference → memo(BlockNode) chỉ render node thật sự đổi.
  const nodeActions = useMemo(
    () => ({ onEdit: openEditor, onDelete: deleteNode, onDuplicate: duplicateNode, onNoteChange: changeNote, onSnapshot: snapshotNow }),
    [openEditor, deleteNode, duplicateNode, changeNote, snapshotNow]
  )

  // Rebind onDelete (giống nodesWithCb) — edge không bao giờ giữ closure cũ,
  // và undo/redo (deep-clone làm mất function) cũng không làm chết nút xóa edge
  const edgesWithCb = useMemo(() => edges.map((e) => ({
    ...e,
    data: { ...e.data, onDelete: handleDeleteEdge, onWaypointsChange: handleEdgeWaypoints },
  })), [edges, handleDeleteEdge, handleEdgeWaypoints])

  const SaveIcon = saveStatus === 'saving' ? Loader
    : saveStatus === 'saved' ? CheckCircle
    : saveStatus === 'error' ? AlertCircle
    : null

  // Luật: workflow có khối interactive không được đặt lịch → khóa nút Lịch chạy
  const schedulerDisabled = isFeatureDisabled(nodes, 'scheduler')

  return (
    <div className="workflow-editor">
      <div className="editor-toolbar">
        <div className="toolbar-left">
          <Button type="text" onClick={onBack} style={{ display: 'flex', alignItems: 'center', gap: '0.375rem' }}>
            <ArrowLeft size="0.875rem" /> {t('workflowEditor.back')}
          </Button>
          <div className="toolbar-sep" />
          <div className="toolbar-info" style={{ overflow: 'hidden', paddingLeft: '0.375rem' }}>
            <div className="toolbar-dot" style={{ background: proj.color, flexShrink: 0 }} />
            <span className="text-secondary text-sm" style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', maxWidth: '9.375rem' }}>{proj.name}</span>
            <span className="text-muted" style={{ flexShrink: 0 }}>/</span>
            <span className="font-semibold" style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', maxWidth: '12.5rem' }}>{wfData?.name || t('workflowEditor.untitled')}</span>
          </div>
        </div>

        <div className="toolbar-center">
          {/* Palette moved to sidebar */}
        </div>

        <div className="toolbar-right">
          <div className="save-status">
            {SaveIcon && <SaveIcon size="0.875rem" className={saveStatus === 'saving' ? 'spinning' : ''} />}
            <span style={{ whiteSpace: 'nowrap' }}>{saveStatus === 'saving' ? t('workflowEditor.saveSaving') : saveStatus === 'saved' ? t('workflowEditor.saveSaved') : saveStatus === 'error' ? t('workflowEditor.saveErrorText') : t('workflowEditor.saveUnsaved')}</span>
          </div>
          <Space>
            <Button icon={<Database size="0.875rem" />} onClick={() => setShowInputModal(true)}>{t('workflowEditor.workflowData')}</Button>
            <Button icon={<History size="0.875rem" />} onClick={() => setShowHistory(true)}>{t('workflowEditor.history')}</Button>
            <Tooltip title={schedulerDisabled ? t('workflowEditor.schedulerDisabledTooltip') : ''}>
              <Button icon={<Calendar size="0.875rem" />} onClick={() => setShowScheduler(true)} disabled={schedulerDisabled}>{t('workflowEditor.schedule')}</Button>
            </Tooltip>
            <Button
              icon={<Terminal size="0.875rem" />}
              onClick={() => setShowLogs(!showLogs)}
              style={showLogs ? {
                background: 'var(--accent-primary)',
                color: '#fff',
                borderColor: 'var(--accent-primary)',
              } : {}}
            >Logs</Button>
            <Button icon={<Save size="0.875rem" />} onClick={handleManualSave} disabled={saveStatus === 'saving'}>{t('common.save')}</Button>
            {isRunning ? (
              <Button danger icon={<Square size="0.875rem" />} onClick={handleStop}>{t('workflowEditor.stop')}</Button>
            ) : (
              <Button type="primary" icon={<Play size="0.875rem" />} onClick={handleRun} disabled={!wfData?.id || checkingStatus}>
                {checkingStatus ? t('common.loading') : t('workflowEditor.run')}
              </Button>
            )}
          </Space>
        </div>
      </div>

      <div className="editor-body">
        {/* Left Sidebar Palette */}
        <div className="sidebar-palette">
          <div className="palette-title">{t('workflowEditor.paletteTitle')}</div>
          <div className="palette-desc">{t('workflowEditor.paletteDesc')}</div>
          <div style={{ padding: '0 0.75rem 0.5rem 0.75rem' }}>
            <Input
              placeholder={t('workflowEditor.paletteSearchPlaceholder')}
              value={searchBlock}
              onChange={e => setSearchBlock(e.target.value)}
              size="small"
              allowClear
            />
          </div>
          <div className="palette-list">
            {(() => {
              const q = searchBlock.toLowerCase();
              const groupsWithItems = BLOCK_GROUPS
                .map(group => ({
                  group,
                  items: group.items.filter(key => {
                    const bt = BLOCK_TYPES[key];
                    if (!bt) return false;
                    const label = tBlockType(t, key, 'label').toLowerCase();
                    const desc = tBlockType(t, key, 'description').toLowerCase();
                    return label.includes(q) || desc.includes(q);
                  }),
                }))
                .filter(g => g.items.length > 0);

              if (groupsWithItems.length === 0) {
                return (
                  <div className="palette-empty">
                    {t('workflowEditor.paletteEmpty', { query: searchBlock })}
                  </div>
                );
              }
              return null;
            })()}
            {BLOCK_GROUPS.map(group => {
              const q2 = searchBlock.toLowerCase();
              const groupItems = group.items.filter(key => {
                const bt = BLOCK_TYPES[key];
                if (!bt) return false;
                const label = tBlockType(t, key, 'label').toLowerCase();
                const desc = tBlockType(t, key, 'description').toLowerCase();
                return label.includes(q2) || desc.includes(q2);
              });

              if (groupItems.length === 0) return null;

              return (
                <div key={group.title} className="palette-group">
                  <div className="palette-group-title">{group.title}</div>
                  {groupItems.map(key => {
                    const bt = BLOCK_TYPES[key];
                    return (
                      <div
                        key={key}
                        className="palette-item"
                        onDragStart={(event) => onDragStart(event, key)}
                        draggable
                        style={{ borderLeftColor: bt.color }}
                      >
                        <div className="palette-icon" style={{ color: bt.color }}>{bt.icon}</div>
                        <div className="palette-info">
                          <div className="palette-label">{tBlockType(t, key, 'label')}</div>
                          <div className="palette-desc-text">{tBlockType(t, key, 'description')}</div>
                        </div>
                      </div>
                    );
                  })}
                </div>
              );
            })}
          </div>
        </div>

        {/* Canvas Area */}
        <div className="canvas-area" ref={reactFlowWrapper}>
          <NodeActionsContext.Provider value={nodeActions}>
          <ReactFlow
            nodes={nodes}
            edges={edgesWithCb}
            onNodesChange={handleNodesChange}
            onEdgesChange={handleEdgesChange}
            onConnect={onConnect}
            onDrop={(e) => {
              takeSnapshot(nodesRef.current, edgesRef.current)
              onDrop(e)
            }}
            onDragOver={onDragOver}
            onNodeDragStart={() => takeSnapshot(nodesRef.current, edgesRef.current)}
            onNodeDoubleClick={(e, node) => openEditor(node.id)}
            snapToGrid
            snapGrid={[20, 20]}
            nodeTypes={nodeTypes}
            edgeTypes={edgeTypes}
            defaultEdgeOptions={{
              animated: true, type: 'default',
              markerEnd: { type: MarkerType.ArrowClosed, color: '#0d9488' },
            }}
            style={{ background: 'transparent' }}
          >
            <Background variant={BackgroundVariant.Dots} gap={20} size={2} color="var(--canvas-dot)" />
            <Controls style={{ background:'var(--bg-elevated)', border:'1px solid var(--border-default)', borderRadius:10 }} />
            <MiniMap
              style={{ background:'var(--bg-elevated)', border:'1px solid var(--border-default)', borderRadius:10 }}
              nodeColor={(n) => {
                if (!n?.data?.type) return '#6c63ff'
                return BLOCK_TYPES[n.data.type]?.color || '#6c63ff'
              }}
              maskColor="var(--canvas-mask)"
            />
          </ReactFlow>
          </NodeActionsContext.Provider>
        </div>

        {showLogs && (
          <LogViewer
            runId={viewingRunId}
            isRunning={isRunning && viewingRunId === currentRunId}
            // Run mà màn hình này đang tự mở SSE (effect [currentRunId] bên trên).
            // LogViewer chỉ được bỏ qua mở stream cho ĐÚNG run đó — mọi run khác
            // (run cũ, hoặc run song song do lệnh Telegram sinh ra) phải tự stream.
            streamedRunId={currentRunId}
            onClose={() => setShowLogs(false)}
          />
        )}
      </div>

      <Drawer
        title={
          <Space>
            <History size={16} color="var(--accent-warning)" />
            <span style={{ fontWeight: 600 }}>{t('workflowEditor.historyDrawerTitle')}</span>
            <Tag variant="filled" style={{ margin: 0 }}>{wfData?.name}</Tag>
          </Space>
        }
        placement="right"
        size="large"
        onClose={() => setShowHistory(false)}
        open={showHistory}
        styles={{ body: { padding: 16 } }}
        extra={
          <Space>
            <Button type="default" icon={<RefreshCw size={14} />} size="small" onClick={() => historyPanelRef.current?.loadHistory()}>
              {t('workflowEditor.refresh')}
            </Button>
            <Popconfirm title={t('workflowEditor.deleteAllHistoryConfirm')} onConfirm={handleDeleteHistory} okText={t('common.delete')} cancelText={t('common.cancel')} placement="bottomRight">
              <Button type="primary" danger icon={<Trash2 size={14} />} size="small">
                {t('workflowEditor.deleteHistoryBtn')}
              </Button>
            </Popconfirm>
          </Space>
        }
      >
        <WorkflowHistoryPanel 
          ref={historyPanelRef}
          workflowId={wfData?.id} 
          onViewLog={(runId) => {
            setViewingRunId(runId)
            setShowHistory(false)
            setShowLogs(true)
          }}
        />
      </Drawer>

      {editingNode && (
        <BlockEditorModal
          node={editingNode}
          open={!!editingNode}
          onClose={() => setEditingNode(null)}
          onSave={handleSaveBlock}
          onUpdate={handleUpdateNode}
          inputKeys={inputKeys}
          workflowId={wfData?.id}
          projectId={project?.id}
        />
      )}

      <InputJsonModal
        open={showInputModal}
        onClose={(updatedData) => {
          setShowInputModal(false)
          if (updatedData) {
            setInputData(updatedData)
            setInputKeys(Object.keys(updatedData))
          }
        }}
        workflowId={wfData?.id}
        projectId={project?.id}
        initialData={inputData}
      />

      {showScheduler && (
        <SchedulerPanel workflow={wfData} onClose={() => setShowScheduler(false)} />
      )}

      {pendingInput && (
        <InputVarsModal
          runId={pendingInput.runId}
          spec={pendingInput}
          onDone={() => setPendingInput(null)}
        />
      )}

      <style>{`
        .workflow-editor { display: flex; flex-direction: column; height: 100%; overflow: hidden; background: var(--bg-base); }
        .editor-toolbar { 
          display: flex; align-items: center; justify-content: space-between; 
          padding: 0 var(--space-6); height: var(--navbar-height); 
          background: var(--bg-surface); 
          border-bottom: 1px solid var(--border-default); 
          flex-shrink: 0; gap: var(--space-4); 
          box-shadow: var(--shadow-sm);
          z-index: 10;
        }
        .toolbar-left, .toolbar-right { display: flex; align-items: center; gap: var(--space-3); flex: 1; }
        .toolbar-right { justify-content: flex-end; }
        .toolbar-sep { width: 1px; height: 1.25rem; background: var(--border-default); }
        .toolbar-info { display: flex; align-items: center; gap: 0.5rem; font-size: 0.9rem; margin-left: 1rem; }
        .toolbar-dot { width: 0.625rem; height: 0.625rem; border-radius: 50%; box-shadow: 0 0 4px currentColor; }
        
        .editor-body { flex: 1; display: flex; overflow: hidden; position: relative; }
        
        /* Sidebar Palette Styles */
        .sidebar-palette {
          width: 17.5rem;
          background: var(--bg-surface);
          border-right: 1px solid var(--border-default);
          display: flex;
          flex-direction: column;
          overflow-y: auto;
          flex-shrink: 0;
          z-index: 5;
        }
        .palette-title {
          font-weight: 600;
          font-size: 1.05rem;
          padding: 1.25rem 1.25rem 0.25rem 1.25rem;
          color: var(--text-primary);
        }
        .palette-desc {
          font-size: 0.8rem;
          color: var(--text-muted);
          padding: 0 1.25rem 1rem 1.25rem;
        }
        .palette-list {
          padding: 1rem 1.25rem;
          display: flex;
          flex-direction: column;
          gap: 1.25rem;
        }
        .palette-empty {
          font-size: 0.8rem;
          color: var(--text-muted);
          text-align: center;
          padding: 1.5rem 0.75rem;
          line-height: 1.5;
        }
        .palette-group {
          display: flex;
          flex-direction: column;
          gap: 0.625rem;
        }
        .palette-group-title {
          font-size: 0.75rem;
          font-weight: 600;
          color: var(--text-muted);
          text-transform: uppercase;
          letter-spacing: 0.05em;
          padding-left: 0.125rem;
        }
        .palette-item {
          display: flex;
          align-items: center;
          gap: 0.75rem;
          padding: 0.625rem 0.75rem;
          background: var(--bg-elevated);
          border: 1px solid var(--border-default);
          border-left-width: 0.25rem;
          border-radius: var(--radius-md);
          cursor: grab;
          transition: all var(--transition-fast);
        }
        .palette-item:hover {
          background: var(--bg-hover);
          transform: translateY(-2px);
          box-shadow: var(--shadow-sm);
          border-right-color: var(--border-accent);
          border-top-color: var(--border-accent);
          border-bottom-color: var(--border-accent);
        }
        .palette-item:active {
          cursor: grabbing;
        }
        .palette-icon {
          display: flex;
          align-items: center;
          justify-content: center;
          background: var(--bg-surface);
          padding: 0.375rem;
          border-radius: var(--radius-sm);
          border: 1px solid var(--border-default);
        }
        .palette-info {
          display: flex;
          flex-direction: column;
          gap: 0.125rem;
          overflow: hidden;
        }
        .palette-label {
          font-weight: 600;
          font-size: 0.85rem;
          color: var(--text-primary);
          overflow: hidden;
          text-overflow: ellipsis;
          white-space: nowrap;
        }
        .palette-desc-text {
          font-size: 0.75rem;
          color: var(--text-secondary);
          overflow: hidden;
          text-overflow: ellipsis;
          white-space: nowrap;
        }

        .canvas-area { flex: 1; background: var(--bg-base); position: relative; min-width: 400px; min-height: 300px; }
        
        .save-status { display: flex; align-items: center; gap: 0.375rem; font-size: 0.8rem; font-weight: 500; color: var(--text-muted); padding: 0 0.75rem; }
        .save-status svg { color: var(--accent-success); }

        .edge-waypoint {
          position: absolute; width: 12px; height: 12px; border-radius: 50%;
          background: var(--accent-primary); border: 2px solid var(--bg-surface);
          box-shadow: 0 0 0 1px rgba(0,0,0,0.2); cursor: grab; pointer-events: all;
          touch-action: none;
        }
        .edge-waypoint:hover { box-shadow: 0 0 0 4px var(--accent-primary-glow); }
        .edge-waypoint:active { cursor: grabbing; }

        .edge-delete-btn { width: 1.5rem; height: 1.5rem; background: var(--bg-surface); border: 1px solid var(--accent-danger); border-radius: 50%; display: flex; align-items: center; justify-content: center; cursor: pointer; color: var(--accent-danger); transition: all 0.2s; box-shadow: var(--shadow-sm); }
        .edge-delete-btn:hover { background: var(--accent-danger); color: white; transform: scale(1.15); box-shadow: 0 4px 12px rgba(239,68,68,0.4); }

        .react-flow__controls button { background: var(--bg-surface) !important; color: var(--text-secondary) !important; border: none !important; border-bottom: 1px solid var(--border-default) !important; transition: all 0.2s; }
        .react-flow__controls button:hover { background: var(--bg-hover) !important; color: var(--text-primary) !important; }
        .react-flow__controls svg path { fill: currentColor !important; }
        .react-flow__edge-path { stroke-width: 2 !important; }
        .react-flow__node { overflow: visible !important; }
      `}</style>
    </div>
  )
}

// Dạng lưu xuống DB của graph (bỏ callback + trạng thái chạy tạm). Dùng chung cho
// autosave và mốc "đã lưu" để biết graph có thật sự thay đổi không.
function serializeGraph(currentNodes, currentEdges) {
  const graph = {
    nodes: currentNodes.map(n => {
      const cleanData = { ...n.data }
      delete cleanData.onDelete
      delete cleanData.onEdit
      delete cleanData.onDuplicate
      // Trạng thái chạy chỉ tồn tại trong phiên xem hiện tại — KHÔNG persist, nếu không
      // autosave lúc đang chạy sẽ đóng băng 'running' vào DB (khối nháy xanh mãi mãi).
      delete cleanData.runStatus
      return {
        id: n.id,
        type: n.type,
        position: n.position,
        data: cleanData,
        // Ghi chú kéo giãn được, mà width/height nằm NGOÀI data → phải lưu riêng ở
        // đây, nếu không tải lại trang là kích thước về mặc định.
        ...(n.type === 'note' ? { width: n.width ?? n.measured?.width, height: n.height ?? n.measured?.height } : {}),
      }
    }),
    edges: currentEdges,
  }
  return JSON.stringify(graph)
}

export default function WorkflowEditor(props) {
  return (
    <ReactFlowProvider>
      <WorkflowEditorInner {...props} />
    </ReactFlowProvider>
  )
}
