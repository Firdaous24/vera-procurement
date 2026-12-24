import { useEffect, useState } from "react";
import { onMessage } from "./toastStore";

/** The single place where short messages appear. */
export function Toast() {
  const [message, setMessage] = useState({ text: "", visible: false });
  useEffect(() => {
    let timer = 0;
    onMessage((text) => {
      window.clearTimeout(timer);
      setMessage({ text, visible: true });
      timer = window.setTimeout(() => setMessage({ text: "", visible: false }), 6000);
    });
    return () => {
      window.clearTimeout(timer);
      onMessage(null);
    };
  }, []);
  return (
    <div className={message.visible ? "v toast on" : "v toast"} role="status">
      {message.text}
    </div>
  );
}
