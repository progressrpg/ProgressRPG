import React, { Suspense } from "react";
import LoginMomentHold from "../components/LoginMoment/LoginMomentHold";
import { Routes, Route } from "react-router";
import { routes } from "./routesConfig";

function AppRoutes() {
  return (
    <Suspense fallback={<><div>Loading page...</div><LoginMomentHold /></>}>
      <Routes>
        {routes.map(({ path, element }, idx) => (
          <Route key={idx} path={path} element={element} />
        ))}
      </Routes>
    </Suspense>
  );
}

export default AppRoutes;
