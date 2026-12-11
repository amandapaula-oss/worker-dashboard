import React, { useEffect, useState } from "react";

/**
 * Aviso de cold start: aparece depois de 5s de loading e mostra o tempo correndo.
 *
 * Existe porque o backend roda no plano free do Render (0,1 CPU) e o cache da
 * nova_base e em memoria — todo restart zera. Quem abre o dash com o cache frio
 * espera a reconstrucao inteira. Sem este aviso a tela fica calada e parece
 * quebrada, nao lenta.
 *
 * O keep-alive do GitHub Actions bate em /health/warm de 5 em 5 min para que
 * isso quase nunca apareca.
 */
export default function WarmUpNotice() {
  const [elapsed, setElapsed] = useState(0);
  const [show, setShow] = useState(false);
  useEffect(() => {
    const t0 = Date.now();
    const id = setInterval(() => {
      const s = Math.floor((Date.now() - t0) / 1000);
      setElapsed(s);
      if (s >= 5) setShow(true);
    }, 1000);
    return () => clearInterval(id);
  }, []);
  if (!show) return null;
  return (
    <div style={{ marginTop: 16, color: "#6b7fa3", fontSize: "0.85rem", textAlign: "center" }}>
      <span style={{ fontSize: 18, marginRight: 6 }}>⏳</span>
      Aguardando servidor... <strong>{elapsed}s</strong>
      <div style={{ marginTop: 4, fontSize: "0.78rem", opacity: 0.7 }}>
        O servidor pode demorar até 2 min para acordar na primeira vez.
      </div>
    </div>
  );
}
