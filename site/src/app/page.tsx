import Nav from "@/components/Nav";
import ChatHero from "@/components/ChatHero";
import Results from "@/components/Results";
import Pipeline from "@/components/Pipeline";
import Findings from "@/components/Findings";
import Method from "@/components/Method";
import Footer from "@/components/Footer";

export default function Home() {
  return (
    <>
      <Nav />
      <main>
        <ChatHero />
        <Results />
        <Pipeline />
        <Findings />
        <Method />
      </main>
      <Footer />
    </>
  );
}
