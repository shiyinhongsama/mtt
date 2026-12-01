import { useState, type FormEvent } from "react";
import { getApiBase, setApiBase } from "../api/client";
import Button from "./ui/Button";
import Sheet from "./ui/Sheet";
import styles from "./ServerAddressSheet.module.css";

/** 设备级服务器设置；切换账号或服务器后的清理由调用方负责。 */
export default function ServerAddressSheet({ onClose, onSaved }: {
  onClose: () => void;
  onSaved: (address: string) => void;
}) {
  const [address, setAddress] = useState(getApiBase());
  const [error, setError] = useState("");

  const save = (event: FormEvent) => {
    event.preventDefault();
    if (!address.trim()) {
      setError("请输入服务器地址");
      return;
    }
    try {
      onSaved(setApiBase(address));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "服务器地址格式不正确");
    }
  };

  return (
    <Sheet title="服务器地址" onClose={onClose}>
      <form onSubmit={save}>
        <p className={styles.hint}>填写运行忙里偷题服务端的电脑或服务器地址。地址只保存在当前设备。</p>
        <div className="field">
          <label htmlFor="server-address">HTTP / HTTPS 地址</label>
          <input
            id="server-address"
            value={address}
            onChange={(event) => { setAddress(event.target.value); setError(""); }}
            placeholder="例如：192.168.31.53:8000"
            autoComplete="url"
            autoCapitalize="none"
            autoCorrect="off"
            inputMode="url"
            required
          />
        </div>
        <p className={styles.note}>不带协议时默认使用 HTTP。切换服务器后需要使用该服务器上的账号重新登录。</p>
        {error && <p className={styles.error} role="alert">{error}</p>}
        <Button type="submit" block>保存并使用</Button>
      </form>
    </Sheet>
  );
}
