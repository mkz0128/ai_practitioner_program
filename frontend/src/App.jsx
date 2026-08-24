import { Navigate, Route, Routes } from "react-router-dom";
import AuctionLayout from "./components/AuctionLayout.jsx";
import { ResearchSessionProvider } from "./context/ResearchSession.jsx";
import BrowsePage from "./pages/BrowsePage.jsx";
import HomePage from "./pages/HomePage.jsx";
import LotDetailPage from "./pages/LotDetailPage.jsx";
import ResearchPage from "./pages/ResearchPage.jsx";
import SubscribePage from "./pages/SubscribePage.jsx";

export default function App() {
  return (
    <ResearchSessionProvider>
      <Routes>
        <Route element={<AuctionLayout />}>
          <Route index element={<HomePage />} />
          <Route path="browse" element={<BrowsePage />} />
          <Route path="research" element={<ResearchPage />} />
          <Route path="lots/:lotId" element={<LotDetailPage />} />
          <Route path="subscribe" element={<SubscribePage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </ResearchSessionProvider>
  );
}
