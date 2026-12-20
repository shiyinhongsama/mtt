import { App as AntdApp, Button, Collapse, Form, Input, InputNumber, Modal, Radio, Select, Space, Tag } from "antd";
import { DeleteOutlined, PlusOutlined } from "@ant-design/icons";
import MDEditor from "@uiw/react-md-editor";
import "@uiw/react-md-editor/markdown-editor.css";
import { useEffect, useState } from "react";
import { api } from "../api";
import type { Category, QType, Question, QuestionCreate } from "../types";
import { QTYPE_LABELS } from "../types";
import Md from "./Md";
import { useBankOptions } from "./bankOptions";
import styles from "./QuestionModal.module.css";

export { useBankOptions } from "./bankOptions";

/** 分类下拉：树形拍平成缩进选项 */
export function useCategoryOptions() {
  const [options, setOptions] = useState<{ value: number; label: string }[]>([]);
  useEffect(() => {
    api<Category[]>("/questions/categories/tree")
      .then((tree) => {
        const out: { value: number; label: string }[] = [];
        const walk = (nodes: Category[], depth: number) =>
          nodes.forEach((n) => {
            out.push({ value: n.id, label: `${"　".repeat(depth)}${n.name}` });
            walk(n.children, depth + 1);
          });
        walk(tree, 0);
        setOptions(out);
      })
      .catch(() => undefined);
  }, []);
  return options;
}

/** 包装组件：Form.Item 的 value/onChange 传给 MDEditor（不能直接包 div） */
function MdField({ value, onChange, height, placeholder }: {
  value?: string;
  onChange?: (v?: string) => void;
  height: number;
  placeholder?: string;
}) {
  return (
    <div data-color-mode="light">
      <MDEditor value={value ?? ""} onChange={onChange} height={height} placeholder={placeholder} />
    </div>
  );
}

const MARKDOWN_ANSWER_TYPES: QType[] = ["qa", "scenario"];

interface Props {
  open: boolean;
  /** null = 新建 */
  question: Question | null;
  onClose: () => void;
  onSaved: () => void;
}

/** 题目编辑/新建弹窗；答案区按题型切换：选择/判断/填空/问答。 */
export default function QuestionModal({ open, question, onClose, onSaved }: Props) {
  const { message } = AntdApp.useApp();
  const [form] = Form.useForm();
  const [busy, setBusy] = useState(false);
  const categoryOptions = useCategoryOptions();
  const bankOptions = useBankOptions();
  const qtype: QType = Form.useWatch("qtype", form) ?? "choice";
  const watchStem: string = Form.useWatch("stem", form) ?? "";
  const watchAnswer: string = Form.useWatch("answer", form) ?? "";
  const watchExplain: string = Form.useWatch("explanation", form) ?? "";
  const watchOptions: string[] = Form.useWatch("options", form) ?? [];
  const [optionRows, setOptionRows] = useState<string[]>(["", ""]);
  const [selectedAnswer, setSelectedAnswer] = useState<string>("");

  useEffect(() => {
    if (!open) return;
    if (question) {
      form.setFieldsValue({
        stem: question.stem,
        qtype: question.qtype,
        options: question.options,
        answer: question.answer,
        explanation: question.explanation,
        source: question.source,
        difficulty: question.difficulty,
        tags: question.tags.join(", "),
        category_id: question.category_id,
        bank_id: question.bank_id,
      });
      setOptionRows(question.options.length >= 2 ? question.options : [question.options[0] ?? "", ""]);
      setSelectedAnswer(question.qtype === "choice" ? question.answer : "");
    } else {
      form.resetFields();
      form.setFieldsValue({ qtype: "choice", difficulty: 3 });
      setOptionRows(["", ""]);
      setSelectedAnswer("");
    }
  }, [open, question, form]);

  const syncOptions = (rows: string[]) => {
    setOptionRows(rows);
    const values = rows.map((row) => row.trim()).filter(Boolean);
    if (selectedAnswer && !values.includes(selectedAnswer)) {
      setSelectedAnswer("");
    }
  };

  const addOption = () => syncOptions([...optionRows, ""]);

  const removeOption = (index: number) => {
    const rows = optionRows.filter((_, position) => position !== index);
    syncOptions(rows.length >= 2 ? rows : [...rows, ""]);
  };

  const save = async () => {
    let v: Record<string, any>;
    try {
      v = await form.validateFields();
    } catch {
      message.error("请检查必填项");
      return;
    }
    const answer = qtype === "choice" ? selectedAnswer : String(v.answer ?? "").trim();
    if (!answer) {
      message.error("请填写答案");
      return;
    }
    const options = qtype === "choice"
      ? optionRows.map((row) => row.trim()).filter(Boolean)
      : [];
    if (qtype === "choice" && options.length < 2) {
      message.error("选择题至少需要两个选项");
      return;
    }
    const body: QuestionCreate = {
      stem: v.stem.trim(),
      answer,
      qtype: v.qtype,
      options,
      explanation: (v.explanation ?? "").trim(),
      source: (v.source ?? "").trim(),
      tags: String(v.tags ?? "").split(/[,，]/).map((s: string) => s.trim()).filter(Boolean),
      difficulty: v.difficulty ?? 3,
      category_id: v.category_id ?? null,
      bank_id: v.bank_id ?? null,
    };
    setBusy(true);
    try {
      if (question) {
        await api(`/questions/${question.id}`, { method: "PATCH", body });
        message.success("已保存");
      } else {
        await api("/questions", { method: "POST", body });
        message.success("已存入预览区");
      }
      onSaved();
    } catch (e) {
      message.error(e instanceof Error ? e.message : "保存失败");
    } finally {
      setBusy(false);
    }
  };

  const answerPlaceholder = qtype === "blank"
    ? "填入唯一可接受的答案"
    : qtype === "choice"
      ? "从上面的选项中选择"
      : "写出参考答案";

  return (
    <Modal
      open={open}
      title={question ? `编辑题目 #${question.id}` : "新建题目"}
      onCancel={onClose}
      onOk={save}
      confirmLoading={busy}
      okText="保存"
      cancelText="取消"
      width={820}
      style={{ maxWidth: "calc(100vw - 24px)" }}
      destroyOnClose
    >
      <Form form={form} layout="vertical" requiredMark={false} className={styles.form}>
        <Form.Item name="qtype" label="题型" rules={[{ required: true }]}>
          <Select aria-label="题型" options={(Object.keys(QTYPE_LABELS) as QType[]).map((k) => ({
            value: k, label: QTYPE_LABELS[k],
          }))} />
        </Form.Item>
        <Form.Item name="stem" label="题面"
          rules={[{ required: true, message: "题面不能为空" }, { max: 5000 }]}>
          <MdField height={200} placeholder="一道题只问一件事（支持 Markdown）" />
        </Form.Item>

        {qtype === "choice" && (
          <Form.Item label="选项" required
            extra="标准答案必须与某个选项完全一致">
            <div className={styles.options}>
              {optionRows.map((row, index) => (
                <div className={styles.optionRow} key={index}>
                  <Tag className={styles.optionTag}>{String.fromCharCode(65 + index)}</Tag>
                  <Input
                    value={row}
                    aria-label={`选项 ${index + 1}`}
                    placeholder={`选项 ${index + 1}`}
                    onChange={(event) => {
                      const rows = [...optionRows];
                      rows[index] = event.target.value;
                      syncOptions(rows);
                    }}
                  />
                  <Button
                    type="text"
                    aria-label={`删除选项 ${index + 1}`}
                    icon={<DeleteOutlined />}
                    disabled={optionRows.length <= 2}
                    onClick={() => removeOption(index)}
                  />
                </div>
              ))}
              <Button type="dashed" icon={<PlusOutlined />} onClick={addOption} block>添加选项</Button>
            </div>
          </Form.Item>
        )}

        {qtype === "choice" && (
          <Form.Item label="答案" required
            extra="标准答案必须与某个选项完全一致">
            <Radio.Group aria-label="标准答案" className={styles.answerChoices}
              value={selectedAnswer}
              onChange={(event) => setSelectedAnswer(event.target.value)}>
              {optionRows.map((row, index) => (
                <Radio.Button key={index} value={row.trim()} disabled={!row.trim()}>
                  {String.fromCharCode(65 + index)}. {row.trim() || `选项 ${index + 1}`}
                </Radio.Button>
              ))}
            </Radio.Group>
          </Form.Item>
        )}

        {qtype === "judge" && (
          <Form.Item name="answer" label="答案" rules={[{ required: true, message: "请选择对或错" }]}>
            <Radio.Group optionType="button" buttonStyle="solid">
              <Radio.Button value="对">对</Radio.Button>
              <Radio.Button value="错">错</Radio.Button>
              <Radio.Button value="正确">正确</Radio.Button>
              <Radio.Button value="错误">错误</Radio.Button>
            </Radio.Group>
          </Form.Item>
        )}

        {qtype === "blank" && (
          <Form.Item name="answer" label="答案" rules={[{ required: true, message: "答案不能为空" }]}>
            <Input placeholder={answerPlaceholder} />
          </Form.Item>
        )}

        {MARKDOWN_ANSWER_TYPES.includes(qtype) && (
          <Form.Item name="answer" label="参考答案（支持 Markdown）"
            rules={[{ required: true, message: "参考答案不能为空" }]}>
            <MdField height={200} placeholder="写出参考答案，可用 Markdown 组织要点" />
          </Form.Item>
        )}

        <Form.Item name="explanation" label="讲解（支持 Markdown）">
          <MdField height={140} />
        </Form.Item>
        <Form.Item name="source" label="出处">
          <Input placeholder="笔记/文档位置" />
        </Form.Item>
        <Form.Item name="category_id" label="分类">
          <Select allowClear options={categoryOptions} placeholder="未分类" />
        </Form.Item>
        <Form.Item name="bank_id" label="题库" tooltip="不选则归入默认题库">
          <Select allowClear options={bankOptions} placeholder="默认题库" />
        </Form.Item>
        <Form.Item name="tags" label="标签（逗号分隔）">
          <Input />
        </Form.Item>
        <Form.Item name="difficulty" label="难度（1-5）">
          <InputNumber min={1} max={5} style={{ width: 120 }} />
        </Form.Item>
      </Form>

      <Collapse ghost items={[{
        key: "preview",
        label: "预览（Markdown 渲染效果）",
        children: (
          <div className={styles.preview}>
            <span className={styles.previewLabel}>题面</span>
            <Md>{watchStem || "（空）"}</Md>
            <span className={styles.previewLabel}>答案</span>
            <Md>{watchAnswer || "（空）"}</Md>
            {watchOptions.length > 0 && (
              <>
                <span className={styles.previewLabel}>选项</span>
                <Space direction="vertical" size={4}>
                  {watchOptions.map((option, index) => (
                    <span key={index}>{String.fromCharCode(65 + index)}. {option}</span>
                  ))}
                </Space>
              </>
            )}
            {watchExplain && (
              <>
                <span className={styles.previewLabel}>解析</span>
                <Md>{watchExplain}</Md>
              </>
            )}
          </div>
        ),
      }]} />
    </Modal>
  );
}
