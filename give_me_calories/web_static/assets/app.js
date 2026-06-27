const state = {
  selectedImageData: "",
  toastTimer: null,
};

const elements = {
  mealForm: document.querySelector("#mealForm"),
  currentDate: document.querySelector("#currentDate"),
  mealDescription: document.querySelector("#mealDescription"),
  mealPhoto: document.querySelector("#mealPhoto"),
  uploadTitle: document.querySelector("#uploadTitle"),
  uploadMeta: document.querySelector("#uploadMeta"),
  clearMealButton: document.querySelector("#clearMealButton"),
  estimateButton: document.querySelector("#estimateButton"),
  productForm: document.querySelector("#productForm"),
  productDescription: document.querySelector("#productDescription"),
  productButton: document.querySelector("#productButton"),
  resetTodayButton: document.querySelector("#resetTodayButton"),
  resultCard: document.querySelector("#resultCard"),
  resultDish: document.querySelector("#resultDish"),
  resultDescription: document.querySelector("#resultDescription"),
  resultCalories: document.querySelector("#resultCalories"),
  resultProteins: document.querySelector("#resultProteins"),
  resultFats: document.querySelector("#resultFats"),
  resultCarbs: document.querySelector("#resultCarbs"),
  mealsList: document.querySelector("#mealsList"),
  productsList: document.querySelector("#productsList"),
  toast: document.querySelector("#toast"),
};

const summaryBindings = {
  todayCalories: document.querySelector("#todayCalories"),
  todayProteins: document.querySelector("#todayProteins"),
  todayFats: document.querySelector("#todayFats"),
  todayCarbs: document.querySelector("#todayCarbs"),
  summaryCalories: document.querySelector("#summaryCalories"),
  summaryProteins: document.querySelector("#summaryProteins"),
  summaryFats: document.querySelector("#summaryFats"),
  summaryCarbs: document.querySelector("#summaryCarbs"),
  totalCalories: document.querySelector("#totalCalories"),
};

document.addEventListener("DOMContentLoaded", () => {
  renderCurrentDate();
  loadDashboard();
});

elements.mealForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  setBusy(elements.estimateButton, true, "Считаю...");

  try {
    const data = await requestJSON("/api/estimate", {
      method: "POST",
      body: {
        description: elements.mealDescription.value.trim(),
        imageData: state.selectedImageData,
      },
    });

    renderEstimate(data.estimate);
    renderDashboard(data.dashboard);
    showToast("Запись добавлена в дневник.");
  } catch (error) {
    showToast(error.message);
  } finally {
    setBusy(elements.estimateButton, false, "Оценить КБЖУ");
  }
});

elements.productForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  setBusy(elements.productButton, true, "Сохраняю...");

  try {
    const data = await requestJSON("/api/products", {
      method: "POST",
      body: {
        description: elements.productDescription.value.trim(),
      },
    });

    elements.productDescription.value = "";
    renderDashboard(data.dashboard);
    showToast("Продукт сохранён.");
  } catch (error) {
    showToast(error.message);
  } finally {
    setBusy(elements.productButton, false, "Сохранить продукт");
  }
});

elements.resetTodayButton.addEventListener("click", async () => {
  elements.resetTodayButton.disabled = true;

  try {
    const data = await requestJSON("/api/reset-today", { method: "POST" });
    renderDashboard(data.dashboard);
    showToast(`Удалено записей: ${data.deleted}.`);
  } catch (error) {
    showToast(error.message);
  } finally {
    elements.resetTodayButton.disabled = false;
  }
});

elements.clearMealButton.addEventListener("click", () => {
  elements.mealDescription.value = "";
  elements.mealPhoto.value = "";
  state.selectedImageData = "";
  elements.uploadTitle.textContent = "Добавить фото";
  elements.uploadMeta.textContent = "JPG, PNG или WebP до 10 МБ";
  elements.resultCard.hidden = true;
});

elements.mealPhoto.addEventListener("change", async () => {
  const file = elements.mealPhoto.files?.[0];

  if (!file) {
    state.selectedImageData = "";
    return;
  }

  if (file.size > 10 * 1024 * 1024) {
    elements.mealPhoto.value = "";
    showToast("Фото больше 10 МБ.");
    return;
  }

  state.selectedImageData = await fileToDataURL(file);
  elements.uploadTitle.textContent = file.name;
  elements.uploadMeta.textContent = `${Math.max(1, Math.round(file.size / 1024))} КБ`;
});

elements.productsList.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-delete-product]");

  if (!button) {
    return;
  }

  button.disabled = true;

  try {
    const data = await requestJSON(`/api/products/${button.dataset.deleteProduct}`, {
      method: "DELETE",
    });
    renderDashboard(data.dashboard);
    showToast(data.deleted ? "Продукт удалён." : "Продукт уже удалён.");
  } catch (error) {
    showToast(error.message);
    button.disabled = false;
  }
});

async function loadDashboard() {
  try {
    const data = await requestJSON("/api/dashboard");
    renderDashboard(data);
  } catch (error) {
    showToast(error.message);
  }
}

function renderDashboard(dashboard) {
  const today = dashboard.today ?? emptyNutrition();
  const total = dashboard.total ?? emptyNutrition();

  summaryBindings.todayCalories.textContent = today.calories;
  summaryBindings.todayProteins.textContent = today.proteins;
  summaryBindings.todayFats.textContent = today.fats;
  summaryBindings.todayCarbs.textContent = today.carbs;
  summaryBindings.summaryCalories.textContent = today.calories;
  summaryBindings.summaryProteins.textContent = today.proteins;
  summaryBindings.summaryFats.textContent = today.fats;
  summaryBindings.summaryCarbs.textContent = today.carbs;
  summaryBindings.totalCalories.textContent = `${total.calories} ккал`;

  renderMeals(dashboard.recentMeals ?? []);
  renderProducts(dashboard.products ?? []);
}

function renderEstimate(estimate) {
  elements.resultDish.textContent = estimate.dish_name;
  elements.resultDescription.textContent = estimate.description;
  elements.resultCalories.textContent = estimate.calories;
  elements.resultProteins.textContent = estimate.proteins;
  elements.resultFats.textContent = estimate.fats;
  elements.resultCarbs.textContent = estimate.carbs;
  elements.resultCard.hidden = false;
}

function renderMeals(meals) {
  if (!meals.length) {
    elements.mealsList.innerHTML = `<div class="empty-state">Сегодня здесь появятся блюда.</div>`;
    return;
  }

  elements.mealsList.innerHTML = meals
    .map((meal) => {
      const date = formatDate(meal.created_at);
      return `
        <article class="list-item">
          <div>
            <h3>${escapeHTML(meal.dish_name)}</h3>
            <p>${date} · Б ${meal.proteins} · Ж ${meal.fats} · У ${meal.carbs}</p>
          </div>
          <strong class="list-item__meta">${meal.calories} ккал</strong>
        </article>
      `;
    })
    .join("");
}

function renderProducts(products) {
  if (!products.length) {
    elements.productsList.innerHTML = `<div class="empty-state">Сохранённые продукты появятся здесь.</div>`;
    return;
  }

  elements.productsList.innerHTML = products
    .map((product) => {
      const notes = product.notes ? ` · ${escapeHTML(product.notes)}` : "";
      return `
        <article class="list-item">
          <div>
            <h3>${escapeHTML(product.name)}</h3>
            <p>${escapeHTML(product.serving)} · ${product.calories} ккал · Б ${product.proteins} · Ж ${product.fats} · У ${product.carbs}${notes}</p>
          </div>
          <button class="delete-button" type="button" data-delete-product="${product.id}" aria-label="Удалить продукт" title="Удалить продукт">×</button>
        </article>
      `;
    })
    .join("");
}

async function requestJSON(url, options = {}) {
  const requestOptions = {
    method: options.method ?? "GET",
    headers: {
      Accept: "application/json",
    },
  };

  if (options.body !== undefined) {
    requestOptions.headers["Content-Type"] = "application/json";
    requestOptions.body = JSON.stringify(options.body);
  }

  const response = await fetch(url, requestOptions);
  const data = await response.json();

  if (!response.ok) {
    throw new Error(data.error ?? "Ошибка запроса.");
  }

  return data;
}

function fileToDataURL(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(new Error("Не удалось прочитать файл."));
    reader.readAsDataURL(file);
  });
}

function setBusy(button, isBusy, label) {
  button.disabled = isBusy;
  button.replaceChildren(document.createTextNode(label));

  if (!isBusy && button.dataset.icon) {
    const icon = document.createElement("span");
    icon.setAttribute("aria-hidden", "true");
    icon.textContent = button.dataset.icon;
    button.append(icon);
  }
}

function renderCurrentDate() {
  elements.currentDate.textContent = new Intl.DateTimeFormat("ru-RU", {
    weekday: "long",
    day: "numeric",
    month: "long",
  }).format(new Date());
}

function showToast(message) {
  elements.toast.textContent = message;
  elements.toast.classList.add("is-visible");
  clearTimeout(state.toastTimer);
  state.toastTimer = setTimeout(() => {
    elements.toast.classList.remove("is-visible");
  }, 4200);
}

function emptyNutrition() {
  return {
    calories: 0,
    proteins: 0,
    fats: 0,
    carbs: 0,
  };
}

function formatDate(value) {
  const date = new Date(value);

  if (Number.isNaN(date.getTime())) {
    return "";
  }

  return new Intl.DateTimeFormat("ru-RU", {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);
}

function escapeHTML(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}
