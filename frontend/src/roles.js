// Roles in a company account, as the server names them.

export const ROLE_NAMES = { owner: "Owner", admin: "Admin", member: "Member" };

export const ROLE_ACCESS = {
  owner: "runs the company's account, people and documents",
  admin: "can add and remove documents and invite people",
  member: "can ask questions and read documents",
};

export const isAdmin = (role) => role === "owner" || role === "admin";
