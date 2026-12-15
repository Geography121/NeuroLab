// 目录与正文分开存储，列出历史时无需加载实验数据。
function openWorkspace() {
    return new Promise((resolve, reject) => {
        const request = indexedDB.open("NeuroLabWorkspaceV1", 1);
        request.onupgradeneeded = () => {
            const db = request.result;
            db.createObjectStore("projects", { keyPath: "id", autoIncrement: true });
            db.createObjectStore("snapshots");
        };
        request.onsuccess = () => resolve(request.result);
        request.onerror = () => reject(request.error);
        request.onblocked = () => {
            request.onsuccess = () => request.result.close();
            reject(new Error("数据库打开受阻"));
        };
    });
}

async function runTransaction(stores, mode, action) {
    let db;
    try {
        db = await openWorkspace();
        return await new Promise((resolve, reject) => {
            const tx = db.transaction(stores, mode);
            tx.onabort = () => reject(tx.error);
            const request = action(tx);
            tx.oncomplete = () => resolve(request.result);
        });
    } catch (cause) {
        if (cause?.name === "QuotaExceededError") {
            throw new Error("浏览器存储空间不足，快照未保存。", { cause });
        }
        const operation = mode === "readwrite" ? "保存" : "读取";
        throw new Error(`无法${operation}研究快照，请检查浏览器的本地存储权限和空间。`, { cause });
    } finally {
        db?.close();
    }
}

export async function saveProject(name, state) {
    if (typeof name !== "string" || !name.trim()) {
        throw new Error("请填写研究快照名称。");
    }
    if (state === undefined) throw new Error("缺少研究快照内容。");
    // 打开数据库期间工作台仍可编辑，保留点击保存时的状态。
    let snapshot;
    try {
        snapshot = structuredClone(state);
    } catch (cause) {
        throw new Error("研究快照包含无法复制的内容。", { cause });
    }
    return runTransaction(["projects", "snapshots"], "readwrite", tx => {
        const request = tx.objectStore("projects").add({ name: name.trim(), time: Date.now() });
        // 在同一事务中使用目录生成的编号，正文写入失败时一并回滚。
        request.onsuccess = () => tx.objectStore("snapshots").add(snapshot, request.result);
        return request;
    });
}

export async function listProjects() {
    const projects = await runTransaction(["projects"], "readonly",
        tx => tx.objectStore("projects").getAll());
    return projects.sort((a, b) => b.time - a.time || b.id - a.id);
}

export async function readProject(id) {
    if (!Number.isSafeInteger(id) || id < 1) throw new Error("研究快照编号无效。");
    const state = await runTransaction(["snapshots"], "readonly",
        tx => tx.objectStore("snapshots").get(id));
    if (state === undefined) throw new Error("未找到该研究快照。");
    return state;
}
