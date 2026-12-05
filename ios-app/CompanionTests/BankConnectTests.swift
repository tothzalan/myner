import Foundation
import Testing
@testable import Companion

@Suite struct BankConnectTests {
    @Test func realBanksBringARedirectToCatch() throws {
        let json = #"{"session_id":"s1","auth_url":"https://tilisy.enablebanking.com/x","redirect_url":"https://localhost:8000/callback","return_url":"http://127.0.0.1:8000/enable-banking/return"}"#
        let start = try APIClient.decoder.decode(ConnectStart.self, from: Data(json.utf8))
        let r = try #require(start.redirectCatch)
        let caught = r.rewrite(URL(string: "https://localhost:8000/callback?state=s1&code=a%2Bb")!)
        #expect(caught?.absoluteString == "http://127.0.0.1:8000/enable-banking/return?state=s1&code=a%2Bb")
        // Only the registered redirect is caught: the bank's own pages load as usual.
        #expect(r.rewrite(URL(string: "https://localhost:8000/other?code=x")!) == nil)
        #expect(r.rewrite(URL(string: "https://bank.example/callback?code=x")!) == nil)
        #expect(r.rewrite(URL(string: "http://localhost:8000/callback?code=x")!) == nil)
    }

    @Test func theMockBankNeedsNoCatching() throws {
        let json = #"{"session_id":"s1","auth_url":"http://127.0.0.1:8000/mock-bank/consent?session=s1"}"#
        let start = try APIClient.decoder.decode(ConnectStart.self, from: Data(json.utf8))
        #expect(start.redirectCatch == nil)
    }

    @Test func aRefusedBankComesBackAsCancelled() {
        let url = URL(string: "otis://connected?session=s1&error=cancelled")!
        #expect(OnboardingMachine.callback(url, expecting: "s1") == .cancelled)
        #expect(OnboardingMachine.callback(URL(string: "otis://connected?session=s1&error=failed")!, expecting: "s1") == .invalid)
    }
}
