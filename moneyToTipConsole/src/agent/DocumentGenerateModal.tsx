import { UploadOutlined } from "@ant-design/icons";
import { Alert, Button, Form, InputNumber, Modal, Select, Typography, Upload } from "antd";
import { useEffect, useState } from "react";
import { agentApi } from "../agent/api";
import type { AgentRun } from "../agent/types";
import { useBankOptions } from "../components/bankOptions";
import styles from "./DocumentGenerateModal.module.css";

const ACCEPT = ".md,.markdown,.txt,.pdf,.docx";
const DEFAULT_MAX_BYTES = 5 * 1024 * 1024;
const mb = (bytes: number) => `${(bytes / 1024 / 1024).toFixed(1)}MB`;

export default function DocumentGenerateModal({ open, onClose, onStarted }: {
  open: boolean;
  onClose: () => void;
  onStarted: (run: AgentRun) => void;
}) {
  const [file, setFile] = useState<File | null>(null);
  const [count, setCount] = useState(10);
  const [maxCount, setMaxCount] = useState(20);
  const [maxBytes, setMaxBytes] = useState(DEFAULT_MAX_BYTES);
  const [bankId, setBankId] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const bankOptions = useBankOptions();

  useEffect(() => {
    agentApi.modelStatus().then((status) => {
      setMaxCount(status.generation_max_count ?? 20);
      setMaxBytes(status.document_max_upload_bytes ?? DEFAULT_MAX_BYTES);
      setCount((current) => Math.min(current, status.generation_max_count ?? 20));
    }).catch(() => undefined);
  }, []);

  const submit = async () => {
    if (!file) {
      setError("请先选择一个文档");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const document = await agentApi.uploadDocument(file);
      const result = await agentApi.generateDocument(document.id, { count, bank_id: bankId });
      onStarted(result.run);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "上传或生成失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal title="上传文档生成面试题" open={open} onCancel={onClose} footer={null} destroyOnClose width={560}>
      <Typography.Paragraph type="secondary" className={styles.intro}>
        支持 Markdown、TXT、PDF、DOCX，单个文件不超过 {mb(maxBytes)}。系统会保留来源和证据，候选题经你审核后才会进入待确认。
      </Typography.Paragraph>
      <Upload.Dragger
        accept={ACCEPT}
        maxCount={1}
        beforeUpload={(next) => {
          if (next.size > maxBytes) {
            setError(`文件不能超过 ${mb(maxBytes)}`);
            setFile(null);
            return false;
          }
          setFile(next);
          setError("");
          return false;
        }}
        onRemove={() => setFile(null)}
        className={styles.upload}
      >
        <p className={styles.uploadIcon}><UploadOutlined /></p>
        <p className={styles.uploadText}>点击选择或拖拽文档到这里</p>
        <p className={styles.uploadHint}>Markdown / TXT / PDF / DOCX</p>
      </Upload.Dragger>
      {file && <Typography.Text className={styles.fileName}>{file.name}</Typography.Text>}
      <div className={styles.formRow}>
        <Form.Item label="生成数量" className={styles.countItem}>
          <InputNumber min={1} max={maxCount} value={count} onChange={(value) => setCount(Math.min(Number(value) || 10, maxCount))} />
        </Form.Item>
        <Form.Item label="目标题库" className={styles.bankItem}>
          <Select
            value={bankId}
            onChange={setBankId}
            allowClear
            placeholder="默认题库"
            options={bankOptions}
            className={styles.bankSelect}
          />
        </Form.Item>
      </div>
      <Alert type="info" showIcon message="生成的是候选题，不会直接进入复习队列；请在任务中心检查证据后接受。" />
      {error && <Alert type="error" showIcon message={error} className={styles.error} />}
      <div className={styles.actions}>
        <Button onClick={onClose} disabled={busy}>取消</Button>
        <Button type="primary" icon={<UploadOutlined />} loading={busy} onClick={submit}>
          上传并生成
        </Button>
      </div>
    </Modal>
  );
}
