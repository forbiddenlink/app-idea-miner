import axios from "axios";

// FastAPI sends `detail` as a string for HTTPException and as a list of
// {loc, msg, type} objects for a 422 validation error. Rendering the list
// as a React child crashes the whole app, so flatten it to text.
function errorDetailMessage(detail: unknown): string {
  if (typeof detail === "string" && detail) return detail;
  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) =>
        typeof item?.msg === "string"
          ? item.msg.replace(/^Value error, /, "")
          : null,
      )
      .filter((msg): msg is string => Boolean(msg));
    if (messages.length > 0) return messages.join(" ");
  }
  return "Something went wrong";
}

export function requestErrorMessage(err: unknown): string {
  return axios.isAxiosError(err)
    ? errorDetailMessage(err.response?.data?.detail)
    : "An unexpected error occurred";
}
