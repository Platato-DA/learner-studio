(() => {
  const zh = (navigator.language || "").toLowerCase().startsWith("zh");
  const text = zh ? {
    loading: "正在准备学习空间…",
    failed: "学习空间未能启动。",
    logs: "查看日志",
    retry: "重试",
    quit: "退出",
    invokeFailed: "操作未完成，请查看日志。"
  } : {
    loading: "Preparing your learning space…",
    failed: "Your learning space could not start.",
    logs: "View logs",
    retry: "Retry",
    quit: "Quit",
    invokeFailed: "The action did not complete. Check the logs."
  };

  const loading = document.getElementById("loading");
  const failure = document.getElementById("failure");
  const failureTitle = document.getElementById("failure-title");
  const failureDetail = document.getElementById("failure-detail");
  const loadingText = document.getElementById("loading-text");
  const logsButton = document.getElementById("logs-button");
  const retryButton = document.getElementById("retry-button");
  const quitButton = document.getElementById("quit-button");

  document.documentElement.lang = zh ? "zh-CN" : "en";
  loadingText.textContent = text.loading;
  failureTitle.textContent = text.failed;
  logsButton.textContent = text.logs;
  retryButton.textContent = text.retry;
  quitButton.textContent = text.quit;

  function invoke(command) {
    const api = window.__TAURI__ && window.__TAURI__.core;
    if (!api || typeof api.invoke !== "function") {
      return Promise.reject(new Error("Tauri IPC is unavailable"));
    }
    return api.invoke(command);
  }

  window.__learnerStudioSetLoading = () => {
    failure.hidden = true;
    loading.hidden = false;
    failureDetail.textContent = "";
  };

  window.__learnerStudioShowError = (message) => {
    loading.hidden = true;
    failure.hidden = false;
    failureDetail.textContent = String(message || "").trim();
    failureDetail.title = failureDetail.textContent;
  };

  logsButton.addEventListener("click", () => {
    invoke("open_desktop_logs").catch(() => {
      failureDetail.textContent = text.invokeFailed;
    });
  });

  retryButton.addEventListener("click", () => {
    window.__learnerStudioSetLoading();
    invoke("retry_sidecar").catch((error) => {
      window.__learnerStudioShowError(error instanceof Error ? error.message : String(error));
    });
  });

  quitButton.addEventListener("click", () => {
    invoke("quit_app").catch(() => window.close());
  });
})();
